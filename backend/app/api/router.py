import uuid
import json
import logging
import re
import asyncio
import html as html_lib
import httpx
import os
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update, func


from app.core.database import get_db, AsyncSessionLocal
from app.core.config import settings
from app.models.entities import (
    WorkspaceEntity, CollectionEntity, DocumentEntity, ChunkEntity,
    ResearchRunEntity, RunSpanEntity, CollectionMemoryEntity
)
from app.models.schemas import (
    CreateWorkspaceRequest, CreateCollectionRequest, ResearchRunRequest, FinalReport, RunSpan
)
from app.services.ingestion import DocumentIngestionService
from app.services.embeddings import EmbeddingService, pack_embedding_f32
from app.services.memory import MemoryService
from app.services.resilience import circuit_registry
from app.services.tracing import export_spans_otlp
from app.services.web_search import WebSearchService
from app.crews.flow import ResearchFlowOrchestrator, LLMClient, LLMGenerationError
from app.api.sse import sse_manager, TERMINAL_EVENTS

logger = logging.getLogger(__name__)
api_router = APIRouter()
_active_run_tasks: Dict[str, asyncio.Task] = {}
_env_write_lock = threading.Lock()
MAX_CONCURRENT_RUNS = 3


class _SafeHTMLTextExtractor(HTMLParser):
    """Linear-time HTML text and title extractor that skips script/style blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.text_parts: List[str] = []
        self.title_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs):
        tag_l = tag.lower()
        if tag_l in ("script", "style", "noscript"):
            self._skip_depth += 1
        elif tag_l == "title":
            self._in_title = True

    def handle_endtag(self, tag: str):
        tag_l = tag.lower()
        if tag_l in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag_l == "title":
            self._in_title = False

    def handle_data(self, data: str):
        if self._in_title:
            self.title_parts.append(data)
        if self._skip_depth == 0:
            self.text_parts.append(data)


def _extract_html_text_and_title(raw_html: str) -> Tuple[str, str]:
    parser = _SafeHTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    text = re.sub(r"\s+", " ", " ".join(parser.text_parts)).strip()
    title = html_lib.unescape(" ".join(parser.title_parts))
    title = re.sub(r"[\x00-\x1f\x7f]+", " ", title)
    title = re.sub(r"\s+", " ", title).strip()[:180]
    return text, title


def _validate_upload_content(suffix: str, content: bytes) -> str:
    """Validates basic file magic bytes/encoding and returns a canonical MIME type."""
    if suffix == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="File content does not match '.pdf' format.")
        return "application/pdf"
    if suffix == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(status_code=400, detail="File content does not match '.docx' format.")
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if b"\x00" in content:
        raise HTTPException(status_code=400, detail=f"File content does not match '{suffix}' text format.")
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail=f"File must be valid UTF-8 text for '{suffix}'.")
    if suffix in (".md", ".markdown"):
        return "text/markdown"
    return "text/plain"

@api_router.post("/workspaces")
async def create_workspace(req: CreateWorkspaceRequest, db: AsyncSession = Depends(get_db)):
    ws_id = str(uuid.uuid4())
    ws = WorkspaceEntity(id=ws_id, name=req.name, description=req.description)
    db.add(ws)
    await db.commit()
    return {"id": ws_id, "name": req.name, "description": req.description}

def _set_pagination_headers(
    response: Response, total: int, limit: int, offset: int, returned_count: int
) -> None:
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Has-More"] = "true" if (offset + returned_count) < total else "false"
    response.headers["X-Limit"] = str(limit)
    response.headers["X-Offset"] = str(offset)


@api_router.get("/workspaces")
async def list_workspaces(
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    total = int((await db.execute(select(func.count(WorkspaceEntity.id)))).scalar_one() or 0)
    stmt = (
        select(WorkspaceEntity)
        .order_by(WorkspaceEntity.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    res = await db.execute(stmt)
    workspaces = res.scalars().all()
    _set_pagination_headers(response, total, limit, offset, len(workspaces))
    return [{"id": w.id, "name": w.name, "description": w.description, "created_at": w.created_at} for w in workspaces]

@api_router.post("/collections")
async def create_collection(req: CreateCollectionRequest, db: AsyncSession = Depends(get_db)):
    col_id = str(uuid.uuid4())
    col = CollectionEntity(id=col_id, workspace_id=req.workspace_id, name=req.name, description=req.description)
    db.add(col)
    await db.commit()
    return {"id": col_id, "workspace_id": req.workspace_id, "name": req.name, "description": req.description}

@api_router.get("/collections")
async def list_collections(
    response: Response,
    workspace_id: str = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    count_stmt = select(func.count(CollectionEntity.id))
    stmt = select(CollectionEntity)
    if workspace_id:
        count_stmt = count_stmt.where(CollectionEntity.workspace_id == workspace_id)
        stmt = stmt.where(CollectionEntity.workspace_id == workspace_id)
    total = int((await db.execute(count_stmt)).scalar_one() or 0)
    stmt = stmt.order_by(CollectionEntity.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    collections = res.scalars().all()
    _set_pagination_headers(response, total, limit, offset, len(collections))
    return [{"id": c.id, "workspace_id": c.workspace_id, "name": c.name, "description": c.description} for c in collections]

MAX_UPLOAD_SIZE = 25 * 1024 * 1024  # 25 MB
ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".md", ".markdown", ".txt", ".docx"}

@api_router.post("/collections/{collection_id}/upload")
async def upload_document(
    collection_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    col_stmt = select(CollectionEntity).where(CollectionEntity.id == collection_id)
    col_res = await db.execute(col_stmt)
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")

    # 1. Validate file extension against allowed types
    raw_filename = file.filename or "document.txt"
    suffix = Path(raw_filename).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Allowed formats: .pdf, .md, .markdown, .txt, .docx"
        )

    # 2. Sanitize filename and prevent path traversal
    base_name = Path(raw_filename).name
    safe_filename = re.sub(r"[^\w\-.]", "_", base_name).strip("._")
    if not safe_filename:
        safe_filename = f"document{suffix}"
    elif not safe_filename.lower().endswith(suffix):
        safe_filename = f"{safe_filename}{suffix}"

    file_id = str(uuid.uuid4())
    target_filename = f"{file_id}_{safe_filename}"
    saved_path = (settings.uploads_dir / target_filename).resolve()

    # Enforce strict directory containment inside uploads_dir
    uploads_dir_resolved = settings.uploads_dir.resolve()
    try:
        saved_path.relative_to(uploads_dir_resolved)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path or path traversal detected.")

    # 3. Stream content in 1MB chunks with strict 25MB size cap (prevent DoS)
    chunks_bytes = []
    total_bytes = 0
    chunk_size = 1024 * 1024  # 1 MB
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=413,
                detail="File exceeds maximum allowed upload size (25 MB)."
            )
        chunks_bytes.append(chunk)

    if total_bytes == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    content = b"".join(chunks_bytes)
    canonical_mime = _validate_upload_content(suffix, content)
    content_hash = DocumentIngestionService.compute_hash(content)

    dup_stmt = select(DocumentEntity).where(
        DocumentEntity.collection_id == collection_id,
        DocumentEntity.content_hash == content_hash
    )
    dup_res = await db.execute(dup_stmt)
    if dup_res.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Document with identical content already exists in this collection")

    saved_path.write_bytes(content)

    try:
        chunks, word_count = await asyncio.to_thread(
            DocumentIngestionService.parse_and_chunk, saved_path, safe_filename
        )

        chunk_texts = [c.text for c in chunks]
        embeddings, active_emb_model, active_emb_dim = await EmbeddingService.get_embeddings_batch_with_meta_async(
            chunk_texts, task_type="RETRIEVAL_DOCUMENT"
        )

        doc_entity = DocumentEntity(
            id=file_id,
            collection_id=collection_id,
            filename=safe_filename,
            content_hash=content_hash,
            word_count=word_count,
            chunk_count=len(chunks),
            mime_type=canonical_mime
        )
        db.add(doc_entity)

        for i, c in enumerate(chunks):
            chunk_emb = embeddings[i] if i < len(embeddings) else []
            chunk_dim = len(chunk_emb) or active_emb_dim
            meta = {
                **c.metadata,
                "embedding_model": active_emb_model,
                "embedding_dim": chunk_dim,
            }
            chunk_entity = ChunkEntity(
                id=f"{file_id}_chk_{c.chunk_index:03d}",
                document_id=file_id,
                collection_id=collection_id,
                chunk_index=c.chunk_index,
                locator=c.locator,
                text=c.text,
                metadata_json=json.dumps(meta),
                embedding_blob=pack_embedding_f32(chunk_emb),
                embedding_model=active_emb_model,
                embedding_dim=chunk_dim,
            )
            db.add(chunk_entity)

        await db.commit()
    except (ValueError, zipfile.BadZipFile, ET.ParseError) as parse_err:
        await db.rollback()
        try:
            saved_path.unlink(missing_ok=True)
        except Exception as cleanup_err:
            logger.warning("Failed to remove orphan upload %s: %s", saved_path, cleanup_err)
        logger.warning("Rejected invalid document upload %s: %s", safe_filename, parse_err)
        raise HTTPException(status_code=400, detail="Invalid or unsupported document structure.")
    except Exception:
        await db.rollback()
        try:
            saved_path.unlink(missing_ok=True)
        except Exception as cleanup_err:
            logger.warning("Failed to remove orphan upload %s: %s", saved_path, cleanup_err)
        raise
    return {
        "document_id": file_id,
        "filename": safe_filename,
        "word_count": word_count,
        "chunk_count": len(chunks)
    }

class IngestUrlRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


@api_router.post("/collections/{collection_id}/ingest-url")
async def ingest_url_document(
    collection_id: str,
    req: IngestUrlRequest,
    db: AsyncSession = Depends(get_db),
):
    col_stmt = select(CollectionEntity).where(CollectionEntity.id == collection_id)
    col_res = await db.execute(col_stmt)
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")

    clean_url = (req.url or "").strip()
    if not clean_url or not await WebSearchService.is_safe_public_url_async(clean_url):
        raise HTTPException(
            status_code=400,
            detail="Invalid or disallowed URL. Provide a public http:// or https:// URL.",
        )

    html = await WebSearchService._safe_fetch_html(clean_url)
    if not html:
        raise HTTPException(
            status_code=502,
            detail="Could not fetch readable content from the provided URL.",
        )

    extracted_text = ""
    try:
        import trafilatura

        extracted_text = (await asyncio.to_thread(trafilatura.extract, html)) or ""
    except Exception:
        extracted_text = ""

    fallback_text, parsed_title = await asyncio.to_thread(_extract_html_text_and_title, html)
    if not extracted_text.strip():
        extracted_text = fallback_text

    if not extracted_text.strip():
        raise HTTPException(status_code=400, detail="Could not extract readable text from URL.")

    page_title = parsed_title or clean_url[:180]

    content_hash = DocumentIngestionService.compute_hash(extracted_text.encode("utf-8"))
    dup_stmt = select(DocumentEntity).where(
        DocumentEntity.collection_id == collection_id,
        DocumentEntity.content_hash == content_hash,
    )
    dup_res = await db.execute(dup_stmt)
    if dup_res.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="Web page with identical content already exists in this collection",
        )

    doc_id = str(uuid.uuid4())
    chunks, word_count = DocumentIngestionService.chunk_web_text(extracted_text, page_title, clean_url)
    chunk_texts = [c.text for c in chunks]
    embeddings, active_emb_model, active_emb_dim = await EmbeddingService.get_embeddings_batch_with_meta_async(
        chunk_texts, task_type="RETRIEVAL_DOCUMENT"
    )

    doc_entity = DocumentEntity(
        id=doc_id,
        collection_id=collection_id,
        filename=page_title[:255],
        content_hash=content_hash,
        word_count=word_count,
        chunk_count=len(chunks),
        mime_type="text/html",
    )
    db.add(doc_entity)

    for i, c in enumerate(chunks):
        chunk_emb = embeddings[i] if i < len(embeddings) else []
        chunk_dim = len(chunk_emb) or active_emb_dim
        meta = {
            **c.metadata,
            "url": clean_url,
            "title": page_title,
            "embedding_model": active_emb_model,
            "embedding_dim": chunk_dim,
        }
        db.add(
            ChunkEntity(
                id=f"{doc_id}_chk_{c.chunk_index:03d}",
                document_id=doc_id,
                collection_id=collection_id,
                chunk_index=c.chunk_index,
                locator=c.locator,
                text=c.text,
                metadata_json=json.dumps(meta),
                embedding_blob=pack_embedding_f32(chunk_emb),
                embedding_model=active_emb_model,
                embedding_dim=chunk_dim,
            )
        )

    await db.commit()
    return {
        "document_id": doc_id,
        "id": doc_id,
        "filename": page_title[:255],
        "title": page_title[:255],
        "url": clean_url,
        "word_count": word_count,
        "chunk_count": len(chunks),
    }


@api_router.get("/collections/{collection_id}/documents")
async def list_documents(
    collection_id: str,
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    total = int(
        (
            await db.execute(
                select(func.count(DocumentEntity.id)).where(
                    DocumentEntity.collection_id == collection_id
                )
            )
        ).scalar_one()
        or 0
    )
    stmt = (
        select(DocumentEntity)
        .where(DocumentEntity.collection_id == collection_id)
        .order_by(DocumentEntity.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    res = await db.execute(stmt)
    docs = res.scalars().all()
    _set_pagination_headers(response, total, limit, offset, len(docs))
    return [{
        "id": d.id,
        "filename": d.filename,
        "title": d.filename,
        "word_count": d.word_count,
        "chunk_count": d.chunk_count,
        "created_at": d.created_at
    } for d in docs]


@api_router.get("/collections/{collection_id}/embedding-status")
async def get_collection_embedding_status(
    collection_id: str, db: AsyncSession = Depends(get_db)
):
    col_res = await db.execute(
        select(CollectionEntity).where(CollectionEntity.id == collection_id)
    )
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")

    rows = (
        await db.execute(
            select(
                ChunkEntity.embedding_blob,
                ChunkEntity.embedding_model,
                ChunkEntity.embedding_dim,
                ChunkEntity.metadata_json,
            ).where(ChunkEntity.collection_id == collection_id)
        )
    ).all()

    active_model, expected_dim = EmbeddingService.get_expected_embedding_model_and_dim()
    indexed_models: Dict[str, int] = {}
    indexed_dims: Dict[str, int] = {}
    compatible_chunks = 0

    for blob, col_model, col_dim, raw_meta in rows:
        if blob:
            has_vec = len(blob) >= 4
            stored_model = str(col_model or "unknown")
            stored_dim = int(col_dim or (len(blob) // 4))
        else:
            try:
                meta = json.loads(raw_meta or "{}")
            except Exception:
                meta = {}
            emb = meta.get("embedding") or []
            has_vec = bool(emb)
            stored_model = str(meta.get("embedding_model") or "unknown")
            stored_dim = len(emb) if emb else int(meta.get("embedding_dim") or 0)

        indexed_models[stored_model] = indexed_models.get(stored_model, 0) + 1
        dim_key = str(stored_dim)
        indexed_dims[dim_key] = indexed_dims.get(dim_key, 0) + 1

        if (
            has_vec
            and stored_model == active_model
            and (expected_dim == 0 or stored_dim == expected_dim)
        ):
            compatible_chunks += 1

    total_chunks = len(rows)
    mismatched_chunks = total_chunks - compatible_chunks
    return {
        "collection_id": collection_id,
        "total_chunks": total_chunks,
        "active_mode": settings.app_mode,
        "active_embedding_model": active_model,
        "active_embedding_dim": expected_dim,
        "indexed_models": indexed_models,
        "indexed_dims": indexed_dims,
        "compatible_chunks": compatible_chunks,
        "mismatched_chunks": mismatched_chunks,
        "needs_reindex": total_chunks > 0 and mismatched_chunks > 0,
    }


@api_router.post("/collections/{collection_id}/reindex")
async def reindex_collection(collection_id: str, db: AsyncSession = Depends(get_db)):
    col_res = await db.execute(
        select(CollectionEntity).where(CollectionEntity.id == collection_id)
    )
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")

    t0 = time.perf_counter()
    stmt = (
        select(ChunkEntity)
        .where(ChunkEntity.collection_id == collection_id)
        .order_by(ChunkEntity.document_id.asc(), ChunkEntity.chunk_index.asc())
    )
    chunks = (await db.execute(stmt)).scalars().all()
    if not chunks:
        return {
            "status": "empty",
            "collection_id": collection_id,
            "reindexed_chunks": 0,
            "embedding_model": EmbeddingService.get_active_embedding_model(),
            "embedding_dim": 0,
            "duration_ms": 0,
        }

    chunk_texts = [c.text for c in chunks]
    embeddings, actual_model, actual_dim = (
        await EmbeddingService.get_embeddings_batch_with_meta_async(
            chunk_texts, task_type="RETRIEVAL_DOCUMENT"
        )
    )

    for idx, chunk in enumerate(chunks):
        vec = embeddings[idx] if idx < len(embeddings) else []
        dim = len(vec) or actual_dim
        try:
            meta = json.loads(chunk.metadata_json or "{}")
        except Exception:
            meta = {}
        meta.pop("embedding", None)
        meta["embedding_model"] = actual_model
        meta["embedding_dim"] = dim
        chunk.metadata_json = json.dumps(meta)
        chunk.embedding_blob = pack_embedding_f32(vec)
        chunk.embedding_model = actual_model
        chunk.embedding_dim = dim

    await db.commit()
    duration_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "status": "success",
        "collection_id": collection_id,
        "reindexed_chunks": len(chunks),
        "embedding_model": actual_model,
        "embedding_dim": actual_dim,
        "duration_ms": duration_ms,
    }


@api_router.delete("/documents/{document_id}")
async def delete_document(document_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(DocumentEntity).where(DocumentEntity.id == document_id)
    res = await db.execute(stmt)
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Remove physical file from uploads directory (skip URL-ingested HTML records)
    if doc.mime_type != "text/html":
        try:
            uploads_root = settings.uploads_dir.resolve()
            saved_path = (uploads_root / f"{doc.id}_{doc.filename}").resolve()
            saved_path.relative_to(uploads_root)
            if saved_path.exists():
                saved_path.unlink()
        except Exception as e:
            logger.warning(f"Failed to remove uploaded file {doc.id}_{doc.filename}: {e}")

    invalidated_memories = await MemoryService.invalidate_for_document(
        db, doc.collection_id, document_id
    )
    await db.delete(doc)
    await db.commit()
    return {
        "status": "success",
        "deleted_document_id": document_id,
        "invalidated_memories": invalidated_memories,
    }


@api_router.get("/collections/{collection_id}/memories")
async def list_collection_memories(
    collection_id: str,
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    col_res = await db.execute(
        select(CollectionEntity).where(CollectionEntity.id == collection_id)
    )
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")
    items = await MemoryService.list_memories(db, collection_id, limit=limit)
    return {
        "collection_id": collection_id,
        "count": len(items),
        "memories": items,
    }


@api_router.delete("/collections/{collection_id}/memories/{memory_id}")
async def delete_collection_memory(
    collection_id: str,
    memory_id: str,
    db: AsyncSession = Depends(get_db),
):
    deleted = await MemoryService.delete_memory(db, collection_id, memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory entry not found")
    await db.commit()
    return {"status": "success", "deleted_memory_id": memory_id}


@api_router.delete("/collections/{collection_id}/memories")
async def clear_collection_memories(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
):
    col_res = await db.execute(
        select(CollectionEntity).where(CollectionEntity.id == collection_id)
    )
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")
    deleted_count = await MemoryService.clear_collection_memories(db, collection_id)
    await db.commit()
    return {"status": "success", "deleted_count": deleted_count}



def _spans_to_entities(run_id: str, spans: List[RunSpan]) -> List[RunSpanEntity]:
    return [
        RunSpanEntity(
            id=sp.span_id,
            run_id=run_id,
            parent_span_id=sp.parent_span_id,
            stage=sp.stage,
            name=sp.name,
            start_ms=sp.start_ms,
            end_ms=sp.end_ms,
            duration_ms=sp.duration_ms,
            input_tokens=sp.input_tokens,
            output_tokens=sp.output_tokens,
            estimated_cost_usd=sp.estimated_cost_usd,
            model=sp.model,
            status=sp.status,
            error_message=sp.error_message,
            attributes_json=json.dumps(sp.attributes or {}),
        )
        for sp in spans
    ]


def _entity_to_span_dict(row: RunSpanEntity) -> dict:
    try:
        attrs = json.loads(row.attributes_json or "{}")
    except Exception:
        attrs = {}
    return {
        "span_id": row.id,
        "parent_span_id": row.parent_span_id,
        "run_id": row.run_id,
        "stage": row.stage,
        "name": row.name,
        "start_ms": row.start_ms or 0,
        "end_ms": row.end_ms or 0,
        "duration_ms": row.duration_ms or 0,
        "input_tokens": row.input_tokens or 0,
        "output_tokens": row.output_tokens or 0,
        "estimated_cost_usd": float(row.estimated_cost_usd or 0.0),
        "model": row.model or "",
        "status": row.status or "ok",
        "error_message": row.error_message or "",
        "attributes": attrs if isinstance(attrs, dict) else {},
    }


def _schedule_otlp_export(run_id: str, trace_out: dict, spans: List[RunSpan]) -> None:
    if not settings.otel_exporter_otlp_endpoint or not spans:
        return
    tracer = trace_out.get("tracer")
    if tracer is None:
        return

    async def _run_export():
        try:
            await export_spans_otlp(
                run_id=run_id,
                spans=list(spans),
                run_start_unix_ns=tracer.run_start_unix_ns,
                execution_mode=tracer.execution_mode,
            )
        except Exception as exc:
            logger.warning("Background OTLP export error for %s: %s", run_id, type(exc).__name__)

    asyncio.create_task(_run_export())


@api_router.post("/research/run")
async def start_research_run(req: ResearchRunRequest, db: AsyncSession = Depends(get_db)):
    # Validate collection existence synchronously before launching background work
    col_stmt = select(CollectionEntity).where(CollectionEntity.id == req.collection_id)
    col_res = await db.execute(col_stmt)
    if not col_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Collection not found")

    # Prune completed tasks and enforce concurrency limit
    finished_ids = [rid for rid, t in _active_run_tasks.items() if t.done()]
    for rid in finished_ids:
        _active_run_tasks.pop(rid, None)
    if len(_active_run_tasks) >= MAX_CONCURRENT_RUNS:
        raise HTTPException(
            status_code=429,
            detail="Too many concurrent research runs active. Please wait for a run to finish.",
        )

    run_id = f"run_{uuid.uuid4().hex[:16]}"
    stream_q = sse_manager.create_stream(run_id, active_run_ids=set(_active_run_tasks.keys()))

    async def background_task():
        loop = asyncio.get_running_loop()
        trace_out: dict = {}
        def on_event(event_type: str, data: dict):
            asyncio.run_coroutine_threadsafe(
                sse_manager.emit(run_id, event_type, data),
                loop
            )

        try:
            # Independent database session isolated from the HTTP request-response cycle
            async with AsyncSessionLocal() as session:
                orchestrator = ResearchFlowOrchestrator(session)
                turn_idx = (len(req.conversation_history) + 1) if req.conversation_history else 1
                report = await orchestrator.execute_run(
                    collection_id=req.collection_id,
                    question=req.question,
                    enable_web_search=req.enable_web_search,
                    compare_with_single_agent=req.compare_with_single_agent,
                    conversation_history=req.conversation_history,
                    turn_index=turn_idx,
                    event_callback=on_event,
                    run_id=run_id,
                    mode=req.mode,
                    trace_out=trace_out,
                )

                run_entity = ResearchRunEntity(
                    id=run_id,
                    collection_id=req.collection_id,
                    question=req.question,
                    status="completed",
                    report_json=report.model_dump_json(),
                    metrics_json=report.metrics.model_dump_json(),
                )
                session.add(run_entity)
                if report.spans:
                    session.add_all(_spans_to_entities(run_id, report.spans))
                try:
                    await MemoryService.save_verified_claims_from_report(
                        session, req.collection_id, report
                    )
                except Exception as mem_err:
                    logger.warning(
                        "Failed to persist verified memories for run %s: %s",
                        run_id,
                        mem_err,
                    )
                await session.commit()
                _schedule_otlp_export(run_id, trace_out, report.spans)
        except asyncio.CancelledError:
            partial_spans = list(trace_out["tracer"].spans) if trace_out.get("tracer") else []
            try:
                async with AsyncSessionLocal() as cancel_session:
                    cancel_entity = ResearchRunEntity(
                        id=run_id,
                        collection_id=req.collection_id,
                        question=req.question,
                        status="cancelled",
                        report_json=json.dumps({"status": "cancelled"}),
                        metrics_json="{}",
                    )
                    cancel_session.add(cancel_entity)
                    if partial_spans:
                        cancel_session.add_all(_spans_to_entities(run_id, partial_spans))
                    await cancel_session.commit()
            except Exception as persist_err:
                logger.warning("Failed to persist cancelled run %s: %s", run_id, persist_err)
            _schedule_otlp_export(run_id, trace_out, partial_spans)
            await sse_manager.emit(
                run_id,
                "run_cancelled",
                {"run_id": run_id, "message": "Research run cancelled by user."},
            )
        except Exception as e:
            if isinstance(e, LLMGenerationError):
                err_msg = str(e)
            else:
                logger.exception("Research run %s failed unexpectedly", run_id)
                err_msg = "Research run failed due to an internal error."
            partial_spans = list(trace_out["tracer"].spans) if trace_out.get("tracer") else []
            try:
                async with AsyncSessionLocal() as err_session:
                    err_entity = ResearchRunEntity(
                        id=run_id,
                        collection_id=req.collection_id,
                        question=req.question,
                        status="failed",
                        report_json=json.dumps({"error": err_msg}),
                        metrics_json="{}",
                    )
                    err_session.add(err_entity)
                    if partial_spans:
                        err_session.add_all(_spans_to_entities(run_id, partial_spans))
                    await err_session.commit()
            except Exception as persist_err:
                logger.warning("Failed to persist failed run %s: %s", run_id, persist_err)
            _schedule_otlp_export(run_id, trace_out, partial_spans)
            await sse_manager.emit(run_id, "run_failed", {"error": err_msg})
        finally:
            _active_run_tasks.pop(run_id, None)

    task = asyncio.create_task(background_task())
    _active_run_tasks[run_id] = task
    return {"run_id": run_id, "status": "running"}


@api_router.post("/research/runs/{run_id}/cancel")
async def cancel_research_run(run_id: str):
    task = _active_run_tasks.get(run_id)
    if task is not None and not task.done():
        task.cancel()
        return {"status": "cancelling", "run_id": run_id}
    return {"status": "not_running", "run_id": run_id}


@api_router.get("/collections/{collection_id}/runs")
async def list_collection_runs(
    collection_id: str,
    response: Response,
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    total = int(
        (
            await db.execute(
                select(func.count(ResearchRunEntity.id)).where(
                    ResearchRunEntity.collection_id == collection_id
                )
            )
        ).scalar_one()
        or 0
    )
    stmt = (
        select(ResearchRunEntity)
        .where(ResearchRunEntity.collection_id == collection_id)
        .order_by(ResearchRunEntity.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    res = await db.execute(stmt)
    runs = res.scalars().all()
    _set_pagination_headers(response, total, limit, offset, len(runs))
    return [
        {
            "id": r.id,
            "collection_id": r.collection_id,
            "question": r.question,
            "status": r.status,
            "created_at": r.created_at,
            "metrics": json.loads(r.metrics_json or "{}"),
        }
        for r in runs
    ]


@api_router.delete("/research/runs/{run_id}")
async def delete_research_run(run_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(ResearchRunEntity).where(ResearchRunEntity.id == run_id)
    res = await db.execute(stmt)
    run = res.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    await db.execute(
        update(CollectionMemoryEntity)
        .where(CollectionMemoryEntity.source_run_id == run_id)
        .values(source_run_id=None)
    )
    await db.delete(run)
    await db.commit()
    return {"status": "success", "deleted_run_id": run_id}

@api_router.get("/research/stream/{run_id}")
async def stream_research_events(run_id: str):
    stream_q = sse_manager.get_stream(run_id)
    if stream_q is None:
        raise HTTPException(status_code=404, detail="Research stream not found")

    async def event_generator():
        try:
            while True:
                try:
                    event_type, msg = await asyncio.wait_for(stream_q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    if run_id not in _active_run_tasks and stream_q.empty():
                        break
                    yield ": keepalive\n\n"
                    continue
                yield msg
                if event_type in TERMINAL_EVENTS:
                    break
        finally:
            sse_manager.close_stream(run_id)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@api_router.get("/research/runs/{run_id}")
async def get_research_run(run_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(ResearchRunEntity).where(ResearchRunEntity.id == run_id)
    res = await db.execute(stmt)
    run = res.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    payload = json.loads(run.report_json or "{}")
    if run.status != "completed":
        return {"run_id": run.id, "status": run.status, **payload}
    return payload


@api_router.get("/research/runs/{run_id}/spans")
async def get_research_run_spans(run_id: str, db: AsyncSession = Depends(get_db)):
    run_res = await db.execute(select(ResearchRunEntity).where(ResearchRunEntity.id == run_id))
    run = run_res.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    stmt = (
        select(RunSpanEntity)
        .where(RunSpanEntity.run_id == run_id)
        .order_by(RunSpanEntity.start_ms.asc(), RunSpanEntity.created_at.asc())
    )
    res = await db.execute(stmt)
    rows = res.scalars().all()
    return {
        "run_id": run_id,
        "status": run.status,
        "spans": [_entity_to_span_dict(r) for r in rows],
    }

@api_router.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "app_name": settings.app_name,
        "app_mode": settings.app_mode,
        "llm_model": settings.online_llm_model if settings.app_mode == "online" else settings.local_llm_model,
        "circuit_breakers": circuit_registry.snapshot(settings.llm_circuit_cooldown_seconds),
    }

class SettingsUpdateRequest(BaseModel):
    app_mode: Optional[str] = Field(default=None, max_length=32)
    gemini_api_key: Optional[str] = Field(default=None, max_length=256)
    tavily_api_key: Optional[str] = Field(default=None, max_length=256)
    clear_gemini_key: bool = False
    clear_tavily_key: bool = False
    local_llm_model: Optional[str] = Field(default=None, max_length=128)
    online_llm_model: Optional[str] = Field(default=None, max_length=128)

@api_router.get("/settings")
async def get_settings():
    return {
        "app_mode": settings.app_mode,
        "has_gemini_key": bool(settings.gemini_api_key and settings.gemini_api_key.strip()),
        "has_tavily_key": bool(settings.tavily_api_key and settings.tavily_api_key.strip()),
        "local_llm_model": settings.local_llm_model,
        "online_llm_model": settings.online_llm_model
    }


def sanitize_config_str(val: Optional[str]) -> str:
    """Removes control characters and Unicode line separators to prevent .env injection."""
    if not val:
        return ""
    return re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029]", "", val).strip()

def update_env_file(env_path: Path, updates: dict):
    """Updates key-value pairs in .env atomically with a lock without destroying comments."""
    with _env_write_lock:
        lines = []
        found_keys = set()

        if env_path.exists():
            raw_lines = env_path.read_text(encoding="utf-8").splitlines()
            for line in raw_lines:
                stripped = line.strip()
                if stripped and not stripped.startswith("#") and "=" in stripped:
                    k, _ = stripped.split("=", 1)
                    k_clean = k.strip()
                    if k_clean in updates:
                        val = sanitize_config_str(str(updates[k_clean]))
                        lines.append(f"{k_clean}={val}")
                        found_keys.add(k_clean)
                        continue
                lines.append(line)

        for k, v in updates.items():
            if k not in found_keys:
                val = sanitize_config_str(str(v))
                lines.append(f"{k}={val}")

        env_path.parent.mkdir(parents=True, exist_ok=True)
        payload = "\n".join(lines) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".env.tmp.", dir=str(env_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, env_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

@api_router.post("/settings")
async def update_settings(req: SettingsUpdateRequest):
    # Validate ALL fields into locals before mutating global settings (atomic update)
    new_mode: Optional[str] = None
    new_gemini: Optional[str] = None
    new_tavily: Optional[str] = None
    new_local_model: Optional[str] = None
    new_online_model: Optional[str] = None
    reset_cache = False

    if req.app_mode is not None:
        cleaned_mode = sanitize_config_str(req.app_mode)
        if cleaned_mode in ("online", "offline"):
            new_mode = cleaned_mode
            reset_cache = True
        else:
            raise HTTPException(status_code=400, detail="Invalid app_mode. Must be 'online' or 'offline'.")

    if req.gemini_api_key is not None and "..." not in req.gemini_api_key and "***" not in req.gemini_api_key:
        cleaned_gemini = sanitize_config_str(req.gemini_api_key)
        if cleaned_gemini:
            if not re.fullmatch(r"[a-zA-Z0-9_\-.]+", cleaned_gemini):
                raise HTTPException(status_code=400, detail="Invalid Gemini API key format.")
            new_gemini = cleaned_gemini
            reset_cache = True

    if req.tavily_api_key is not None and "..." not in req.tavily_api_key and "***" not in req.tavily_api_key:
        cleaned_tavily = sanitize_config_str(req.tavily_api_key)
        if cleaned_tavily:
            if not re.fullmatch(r"[a-zA-Z0-9_\-.]+", cleaned_tavily):
                raise HTTPException(status_code=400, detail="Invalid Tavily API key format.")
            new_tavily = cleaned_tavily

    if req.local_llm_model is not None:
        cleaned_model = sanitize_config_str(req.local_llm_model)
        if cleaned_model:
            if not re.fullmatch(r"[a-zA-Z0-9_.:\-/]+", cleaned_model):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid local_llm_model identifier. Only alphanumeric, colon, dash, underscore, slash, and dot characters allowed."
                )
            new_local_model = cleaned_model

    if req.online_llm_model is not None:
        cleaned_online = sanitize_config_str(req.online_llm_model)
        if cleaned_online:
            if not re.fullmatch(r"[a-zA-Z0-9_.:\-/]+", cleaned_online):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid online_llm_model identifier. Only alphanumeric, colon, dash, underscore, slash, and dot characters allowed."
                )
            new_online_model = cleaned_online
            reset_cache = True

    # Apply validated updates
    if new_mode is not None:
        settings.app_mode = new_mode
    if req.clear_gemini_key:
        settings.gemini_api_key = ""
        reset_cache = True
    elif new_gemini is not None:
        settings.gemini_api_key = new_gemini
    if req.clear_tavily_key:
        settings.tavily_api_key = ""
    elif new_tavily is not None:
        settings.tavily_api_key = new_tavily
    if new_local_model is not None:
        settings.local_llm_model = new_local_model
    if new_online_model is not None:
        settings.online_llm_model = new_online_model

    if reset_cache:
        LLMClient.reset_model_cache()
    
    # Persist in-place safely without CRLF injection
    env_path = settings.env_file_path
    update_env_file(env_path, {
        "APP_MODE": settings.app_mode,
        "GEMINI_API_KEY": settings.gemini_api_key,
        "TAVILY_API_KEY": settings.tavily_api_key,
        "ONLINE_LLM_MODEL": settings.online_llm_model,
        "OLLAMA_BASE_URL": settings.ollama_base_url,
        "LOCAL_LLM_MODEL": settings.local_llm_model,
        "LOCAL_EMBEDDING_MODEL": settings.local_embedding_model,
    })

    return {
        "status": "success",
        "app_mode": settings.app_mode,
        "llm_model": settings.online_llm_model if settings.app_mode == "online" else settings.local_llm_model
    }


class VerifyKeyRequest(BaseModel):
    key: Optional[str] = None


@api_router.post("/settings/verify-gemini")
async def verify_gemini_key(req: VerifyKeyRequest):
    provided_key = (req.key or "").strip()
    using_saved_key = not provided_key or "..." in provided_key or "***" in provided_key
    key_to_test = settings.gemini_api_key if using_saved_key else provided_key

    if not key_to_test:
        return {"valid": False, "error": "No API key provided. Please paste your Gemini API key."}

    try:
        from google import genai

        client = genai.Client(api_key=key_to_test)

        # Discover available models supported by this specific API key
        available = []
        pager = await client.aio.models.list()
        async for m in pager:
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions and getattr(m, "name", None):
                available.append(m.name.removeprefix("models/"))

        if not available:
            return {
                "valid": False,
                "error": (
                    "Connected to Google, but no text generation models are"
                    " enabled for this key."
                ),
            }

        # Pick preferred current model
        preferred_models = [
            "gemini-helium",
            "gemini-4-hydrogen",
            "gemini-3.5-flash-lite",
            "gemini-4-neon",
            "gemini-flash-lite-latest",
        ]
        chosen = next((p for p in preferred_models if p in available), None)
        if not chosen:
            chosen = next((m for m in available if "flash" in m), available[0])

        if using_saved_key or key_to_test == settings.gemini_api_key:
            settings.online_llm_model = chosen
            LLMClient.reset_model_cache()
        await client.aio.models.generate_content(model=chosen, contents="Ping")
        return {
            "valid": True,
            "message": f"API Key is valid and active! (Connected to {chosen})",
            "detected_model": chosen,
        }
    except Exception as e:
        logger.warning("Gemini key verification failed: %s", e)
        err_lower = str(e).lower()
        if any(tok in err_lower for tok in ("api key", "invalid", "401", "403")):
            return {"valid": False, "error": "Gemini API key appears invalid or unauthorized."}
        if "429" in err_lower or "quota" in err_lower:
            return {"valid": False, "error": "Gemini API quota exceeded. Please try again later."}
        return {"valid": False, "error": "Could not verify Gemini API key with Google."}

class ResetDataRequest(BaseModel):
    confirm_phrase: str = ""

@api_router.post("/reset-data")
async def reset_all_data(
    req: ResetDataRequest,
    db: AsyncSession = Depends(get_db)
):
    """Wipes all documents, chunks, runs, collections and recreates a clean workspace."""
    if req.confirm_phrase != "CONFIRM_PERMANENT_RESET":
        raise HTTPException(
            status_code=400,
            detail="Confirmation phrase mismatch. Please provide 'CONFIRM_PERMANENT_RESET' to perform a data wipe."
        )
    try:

        # Delete from all tables in proper order
        await db.execute(delete(ChunkEntity))
        await db.execute(delete(DocumentEntity))
        await db.execute(delete(CollectionMemoryEntity))
        await db.execute(delete(RunSpanEntity))
        await db.execute(delete(ResearchRunEntity))
        await db.execute(delete(CollectionEntity))
        await db.execute(delete(WorkspaceEntity))
        await db.commit()

        # Clean uploads folder
        uploads_dir = settings.uploads_dir
        if uploads_dir.exists():
            for item in uploads_dir.glob("*"):
                if item.is_file():
                    try:
                        item.unlink()
                    except Exception:
                        pass

        # Recreate clean default workspace & collection
        ws_id = str(uuid.uuid4())
        workspace = WorkspaceEntity(
            id=ws_id,
            name="Default Research Workspace",
            description="Clean research environment"
        )
        db.add(workspace)

        col_id = str(uuid.uuid4())
        collection = CollectionEntity(
            id=col_id,
            workspace_id=ws_id,
            name="Core Knowledge Base",
            description="Default indexed collection"
        )
        db.add(collection)
        await db.commit()

        return {
            "status": "success",
            "message": "All workspace data reset successfully.",
            "workspace_id": ws_id,
            "collection_id": col_id
        }
    except Exception:
        await db.rollback()
        logger.exception("Failed to reset workspace data")
        raise HTTPException(status_code=500, detail="Failed to reset workspace data.")

class OllamaPullRequest(BaseModel):
    model_name: str = Field(..., min_length=1, max_length=128)

@api_router.get("/ollama/status")
async def get_ollama_status():
    """Checks whether the local Ollama service is reachable and lists installed models."""
    base_url = settings.ollama_base_url.rstrip("/")
    configured_model = settings.local_llm_model.strip()
    try:
        async with httpx.AsyncClient(timeout=2.5, trust_env=False) as client:
            resp = await client.get(f"{base_url}/api/tags")
            if resp.status_code == 200:
                data = resp.json()
                models_raw = data.get("models", [])
                installed_models = [
                    m.get("name", "") for m in models_raw if m.get("name")
                ]
                
                # Check if configured model or its base tag exists
                model_installed = any(
                    m == configured_model
                    or m.startswith(f"{configured_model}:")
                    or configured_model.startswith(f"{m}:")
                    for m in installed_models
                )
                
                return {
                    "running": True,
                    "base_url": base_url,
                    "installed_models": installed_models,
                    "configured_model": configured_model,
                    "model_installed": model_installed
                }
    except Exception:
        pass

    return {
        "running": False,
        "base_url": base_url,
        "installed_models": [],
        "configured_model": configured_model,
        "model_installed": False
    }


@api_router.get("/provider/status")
async def get_provider_status():
    """Returns live readiness status for the active Online (Gemini) or Offline (Ollama) provider."""
    if settings.app_mode == "offline":
        ollama_status = await get_ollama_status()
        configured_model = ollama_status["configured_model"]
        base_url = ollama_status["base_url"]
        if not ollama_status["running"]:
            return {
                "mode": "offline",
                "ready": False,
                "status": "offline",
                "model": configured_model,
                "detail": f"Ollama not running at {base_url} (start with ollama serve)",
            }
        if not ollama_status["model_installed"]:
            return {
                "mode": "offline",
                "ready": False,
                "status": "model_missing",
                "model": configured_model,
                "detail": f"Ollama running, but '{configured_model}' is not pulled",
            }
        return {
            "mode": "offline",
            "ready": True,
            "status": "ready",
            "model": configured_model,
            "detail": f"Ollama running • {configured_model} ready",
        }

    # Online mode (Gemini) — uses models.list() only (zero generation quota cost)
    configured_model = settings.online_llm_model or "gemini-helium"
    if not settings.gemini_api_key:
        return {
            "mode": "online",
            "ready": False,
            "status": "missing_key",
            "model": configured_model,
            "detail": "No Gemini API key configured",
        }

    try:
        from google import genai

        client = genai.Client(api_key=settings.gemini_api_key)
        available: List[str] = []
        pager = await client.aio.models.list()
        async for m in pager:
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions and getattr(m, "name", None):
                available.append(m.name.removeprefix("models/"))

        if configured_model in available:
            return {
                "mode": "online",
                "ready": True,
                "status": "ready",
                "model": configured_model,
                "detail": f"Gemini API key valid • {configured_model} ready",
            }
        if available:
            return {
                "mode": "online",
                "ready": False,
                "status": "model_unavailable",
                "model": configured_model,
                "detail": f"Gemini API key valid, but '{configured_model}' is not enabled for this key",
            }
        return {
            "mode": "online",
            "ready": False,
            "status": "model_unavailable",
            "model": configured_model,
            "detail": "Gemini API key valid, but no text generation models are enabled",
        }
    except Exception as e:
        err_lower = str(e).lower()
        if any(tok in err_lower for tok in ("api key", "invalid", "401", "403", "400")):
            return {
                "mode": "online",
                "ready": False,
                "status": "invalid_key",
                "model": configured_model,
                "detail": "Gemini API key appears invalid or unauthorized",
            }
        return {
            "mode": "online",
            "ready": False,
            "status": "unreachable",
            "model": configured_model,
            "detail": "Could not reach Gemini API to validate key",
        }

@api_router.post("/ollama/pull")
async def pull_ollama_model(req: OllamaPullRequest):
    """Triggers downloading / pulling a local model into Ollama."""
    model_name = req.model_name.strip()
    if not re.match(r"^[a-zA-Z0-9_.:\-/]+$", model_name):
        raise HTTPException(
            status_code=400,
            detail="Invalid model identifier format. Use alphanumeric, dot, colon, hyphen, slash."
        )

    base_url = settings.ollama_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
            resp = await client.post(
                f"{base_url}/api/pull",
                json={"name": model_name, "stream": False}
            )
            if resp.status_code == 200:
                return {
                    "status": "success",
                    "model_name": model_name,
                    "message": f"Model '{model_name}' successfully downloaded into Ollama."
                }
            else:
                logger.warning("Ollama pull failed with HTTP %s: %s", resp.status_code, (resp.text or "")[:240])
                return {
                    "status": "error",
                    "status_code": resp.status_code,
                    "detail": f"Ollama returned HTTP {resp.status_code} while pulling model."
                }
    except Exception as e:
        logger.warning("Ollama pull connection error: %s", e)
        raise HTTPException(
            status_code=502,
            detail="Could not connect to the local Ollama service."
        )






