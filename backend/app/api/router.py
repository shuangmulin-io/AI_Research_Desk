import uuid
import json
import logging
import re
import asyncio
import hmac
import html as html_lib
import httpx
import os
import shutil
import tempfile
import threading
import time
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, or_, update, func


from app.core.database import get_db, AsyncSessionLocal
from app.core.config import (
    is_local_endpoint_url,
    normalize_url_origin,
    settings,
    strip_url_userinfo,
    validate_openai_compat_base_url,
)
from app.models.entities import (
    WorkspaceEntity, CollectionEntity, DocumentEntity, ChunkEntity,
    ResearchRunEntity, RunSpanEntity, CollectionMemoryEntity, MemoryEdgeEntity, QueryCacheEntity,
    UserEntity,
)
from app.models.schemas import (
    CreateWorkspaceRequest, CreateCollectionRequest, ResearchRunRequest, FinalReport, RunSpan
)
from app.services.ingestion import DocumentIngestionService
from app.services.document_preview import build_document_preview
from app.services.batch_upload import (
    BATCH_TERMINAL_EVENTS,
    MAX_BATCH_FILES,
    MAX_CONCURRENT_BATCHES,
    batch_upload_manager,
)
from app.services.embeddings import EmbeddingService, pack_embedding_f32
from app.services.graph_memory import GraphMemoryService
from app.services.memory import MemoryService
from app.services.query_cache import QueryCacheService
from app.services.resilience import circuit_registry
from app.services.auth import (
    AuthService,
    AuthUser,
    authorize_collection,
    authorize_document,
    authorize_run,
    authorize_workspace,
    can_write_workspace,
    clear_session_cookie,
    extract_all_session_tokens,
    extract_session_token,
    get_optional_user,
    require_admin,
    require_user,
    set_session_cookie,
    set_user_task_canceller,
)
from app.services.rate_limit import enforce_rate_limit, get_client_ip
from app.services.secrets import SecretStore, redact_sensitive_text
from app.services.tracing import export_spans_otlp
from app.services.web_search import PinnedOpenAICompatHTTPTransport, WebSearchService
from app.crews.flow import ResearchFlowOrchestrator, LLMClient, LLMGenerationError
from app.api.sse import sse_manager, TERMINAL_EVENTS

logger = logging.getLogger(__name__)
api_router = APIRouter()
_active_run_tasks: Dict[str, asyncio.Task] = {}
_active_run_owners: Dict[str, str] = {}
_active_run_collections: Dict[str, str] = {}
_active_reindex_collections: Set[str] = set()
_auth_register_lock = asyncio.Lock()
_settings_lock = asyncio.Lock()
_env_write_lock = threading.Lock()
MAX_CONCURRENT_RUNS = 3
MAX_WORKSPACES_PER_USER = 3
MAX_COLLECTIONS_PER_WORKSPACE = 10


def _cancel_tasks_for_user(user_id: str) -> None:
    for rid, owner in list(_active_run_owners.items()):
        if owner == user_id:
            task = _active_run_tasks.get(rid)
            if task is not None and not task.done():
                task.cancel()
            _active_run_owners.pop(rid, None)
            _active_run_collections.pop(rid, None)


set_user_task_canceller(_cancel_tasks_for_user)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class GuestSandboxRequest(BaseModel):
    access_code: Optional[str] = Field(default=None, max_length=128)


class LogoutRequest(BaseModel):
    delete_sandbox: bool = False


class DemoVisibilityRequest(BaseModel):
    is_demo_public: bool


def _serialize_auth_user(user: AuthUser) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "is_guest": user.is_guest,
        "expires_at": user.expires_at.isoformat() if user.expires_at else None,
    }


@api_router.get("/auth/me")
async def auth_me(
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    has_admin = await AuthService.has_any_admin(db)
    return {
        "auth_mode": settings.auth_mode,
        "authenticated": user is not None,
        "user": _serialize_auth_user(user) if user else None,
        "has_admin": has_admin,
        "allow_self_signup": settings.allow_self_signup,
        "allow_guest_web_search": settings.allow_guest_web_search,
        "sandbox_code_required": bool(settings.sandbox_access_code),
        "guest_ttl_hours": settings.guest_workspace_ttl_hours,
    }


@api_router.post("/auth/register")
async def auth_register(
    req: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    if settings.auth_mode == "local":
        raise HTTPException(
            status_code=400,
            detail="Account registration is disabled in local single-user mode.",
        )
    enforce_rate_limit(
        request,
        response,
        scope="auth_register",
        subject=get_client_ip(request),
        limit=settings.rate_limit_auth_per_5min,
        window_seconds=300,
        detail="Too many registration attempts. Please wait a few minutes.",
    )
    async with _auth_register_lock:
        has_admin = await AuthService.has_any_admin(db)
        if has_admin and not settings.allow_self_signup:
            raise HTTPException(
                status_code=403,
                detail="Self-registration is disabled on this server. Start a private guest sandbox instead.",
            )
        assigned_role = "admin" if not has_admin else "user"
        try:
            user_entity = await AuthService.register_user(
                db, req.username, req.password, role=assigned_role
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=400, detail="That username is already taken.")

    for old_token in extract_all_session_tokens(request):
        await AuthService.revoke_session(db, old_token)
    raw_token, _ = await AuthService.create_session(db, user_entity)
    set_session_cookie(response, raw_token, settings.session_ttl_hours * 3600)
    return {
        "status": "success",
        "user": {
            "id": user_entity.id,
            "username": user_entity.username,
            "role": user_entity.role,
            "is_guest": False,
            "expires_at": None,
        },
    }


@api_router.post("/auth/login")
async def auth_login(
    req: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    if settings.auth_mode == "local":
        raise HTTPException(
            status_code=400,
            detail="Sign-in is not needed in local single-user mode.",
        )
    import hashlib
    user_bucket = hashlib.sha256((req.username or "").strip().lower().encode("utf-8")).hexdigest()[:24]
    enforce_rate_limit(
        request,
        response,
        scope="auth_login_user",
        subject=user_bucket,
        limit=max(10, settings.rate_limit_auth_per_5min),
        window_seconds=900,
        detail="Too many sign-in attempts for this account. Please wait a few minutes.",
    )
    enforce_rate_limit(
        request,
        response,
        scope="auth_login",
        subject=get_client_ip(request),
        limit=settings.rate_limit_auth_per_5min,
        window_seconds=300,
        detail="Too many sign-in attempts. Please wait a few minutes.",
    )
    user_entity = await AuthService.authenticate_user(db, req.username, req.password)
    if not user_entity:
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    for old_token in extract_all_session_tokens(request):
        await AuthService.revoke_session(db, old_token)
    raw_token, _ = await AuthService.create_session(db, user_entity)
    set_session_cookie(response, raw_token, settings.session_ttl_hours * 3600)
    return {
        "status": "success",
        "user": {
            "id": user_entity.id,
            "username": user_entity.username,
            "role": user_entity.role,
            "is_guest": bool(user_entity.is_guest),
            "expires_at": user_entity.expires_at.isoformat() if user_entity.expires_at else None,
        },
    }


@api_router.post("/auth/guest-sandbox")
async def auth_guest_sandbox(
    req: GuestSandboxRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    if settings.auth_mode == "local":
        raise HTTPException(
            status_code=400,
            detail="Guest sandboxes are used in multi-user hosted mode.",
        )
    enforce_rate_limit(
        request,
        response,
        scope="auth_guest",
        subject=get_client_ip(request),
        limit=settings.rate_limit_auth_per_5min,
        window_seconds=300,
        detail="Too many sandbox creation attempts. Please wait a few minutes.",
    )
    if settings.sandbox_access_code:
        provided = (req.access_code or "").strip()
        if not provided or not hmac.compare_digest(
            provided.encode("utf-8"), settings.sandbox_access_code.encode("utf-8")
        ):
            raise HTTPException(status_code=403, detail="Invalid sandbox access code.")

    active_guests = await AuthService.count_active_guests(db)
    if active_guests >= settings.max_active_guests:
        raise HTTPException(
            status_code=429,
            detail="Maximum number of active guest sandboxes reached. Please try again later.",
        )

    for old_token in extract_all_session_tokens(request):
        await AuthService.revoke_session(db, old_token)
    user_entity, ws_entity, col_entity = await AuthService.create_guest_sandbox(db)
    raw_token, _ = await AuthService.create_session(
        db, user_entity, ttl_hours=settings.guest_workspace_ttl_hours
    )
    set_session_cookie(response, raw_token, settings.guest_workspace_ttl_hours * 3600)
    return {
        "status": "success",
        "user": {
            "id": user_entity.id,
            "username": user_entity.username,
            "role": user_entity.role,
            "is_guest": True,
            "expires_at": user_entity.expires_at.isoformat() if user_entity.expires_at else None,
        },
        "workspace": {
            "id": ws_entity.id,
            "name": ws_entity.name,
            "description": ws_entity.description,
            "owner_id": ws_entity.owner_id,
            "is_demo_public": False,
            "read_only": False,
        },
        "collection": {
            "id": col_entity.id,
            "workspace_id": col_entity.workspace_id,
            "name": col_entity.name,
            "description": col_entity.description,
            "version": int(col_entity.version or 1),
        },
    }


@api_router.post("/auth/logout")
async def auth_logout(
    request: Request,
    response: Response,
    req: Optional[LogoutRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    tokens = extract_all_session_tokens(request)
    deleted_sandbox = False
    if tokens and req and req.delete_sandbox:
        for tok in tokens:
            current = await AuthService.resolve_session(db, tok)
            if current and current.is_guest:
                deleted_sandbox = await AuthService.delete_guest_sandbox(db, current.id)
                break
    for tok in tokens:
        await AuthService.revoke_session(db, tok)
    clear_session_cookie(response)
    return {"status": "success", "deleted_sandbox": deleted_sandbox}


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
async def create_workspace(
    req: CreateWorkspaceRequest,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    if settings.auth_mode == "multiuser" and not user.is_admin:
        ws_count = int(
            (
                await db.execute(
                    select(func.count(WorkspaceEntity.id)).where(
                        WorkspaceEntity.owner_id == user.id
                    )
                )
            ).scalar_one()
            or 0
        )
        if ws_count >= MAX_WORKSPACES_PER_USER:
            raise HTTPException(
                status_code=403,
                detail=f"Maximum of {MAX_WORKSPACES_PER_USER} workspaces per account reached.",
            )
    ws_id = str(uuid.uuid4())
    owner_id = None if settings.auth_mode == "local" else user.id
    ws = WorkspaceEntity(
        id=ws_id,
        name=req.name,
        description=req.description,
        owner_id=owner_id,
        is_demo_public=False,
    )
    db.add(ws)
    await db.commit()
    return {
        "id": ws_id,
        "name": req.name,
        "description": req.description,
        "owner_id": owner_id,
        "is_demo_public": False,
        "read_only": False,
    }


@api_router.post("/workspaces/{workspace_id}/demo-visibility")
async def update_workspace_demo_visibility(
    workspace_id: str,
    req: DemoVisibilityRequest,
    admin: AuthUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    ws = await authorize_workspace(db, workspace_id, admin, write=True)
    ws.is_demo_public = bool(req.is_demo_public)
    await db.commit()
    return {
        "id": ws.id,
        "name": ws.name,
        "is_demo_public": bool(ws.is_demo_public),
    }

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
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    count_stmt = select(func.count(WorkspaceEntity.id))
    stmt = select(WorkspaceEntity)
    if settings.auth_mode == "multiuser":
        if user is None:
            cond = WorkspaceEntity.is_demo_public.is_(True)
            count_stmt = count_stmt.where(cond)
            stmt = stmt.where(cond)
        elif not user.is_admin:
            cond = or_(
                WorkspaceEntity.owner_id == user.id,
                WorkspaceEntity.is_demo_public.is_(True),
            )
            count_stmt = count_stmt.where(cond)
            stmt = stmt.where(cond)

    total = int((await db.execute(count_stmt)).scalar_one() or 0)
    stmt = stmt.order_by(WorkspaceEntity.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    workspaces = res.scalars().all()
    _set_pagination_headers(response, total, limit, offset, len(workspaces))
    return [
        {
            "id": w.id,
            "name": w.name,
            "description": w.description,
            "owner_id": w.owner_id,
            "is_demo_public": bool(w.is_demo_public),
            "read_only": not can_write_workspace(w, user),
            "created_at": w.created_at,
        }
        for w in workspaces
    ]

@api_router.post("/collections")
async def create_collection(
    req: CreateCollectionRequest,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_workspace(db, req.workspace_id, user, write=True)
    if settings.auth_mode == "multiuser" and not user.is_admin:
        col_count = int(
            (
                await db.execute(
                    select(func.count(CollectionEntity.id)).where(
                        CollectionEntity.workspace_id == req.workspace_id
                    )
                )
            ).scalar_one()
            or 0
        )
        if col_count >= MAX_COLLECTIONS_PER_WORKSPACE:
            raise HTTPException(
                status_code=403,
                detail=f"Maximum of {MAX_COLLECTIONS_PER_WORKSPACE} collections per workspace reached.",
            )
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
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    count_stmt = select(func.count(CollectionEntity.id))
    stmt = select(CollectionEntity)
    if workspace_id:
        await authorize_workspace(db, workspace_id, user, write=False)
        count_stmt = count_stmt.where(CollectionEntity.workspace_id == workspace_id)
        stmt = stmt.where(CollectionEntity.workspace_id == workspace_id)
    elif settings.auth_mode == "multiuser" and (user is None or not user.is_admin):
        count_stmt = count_stmt.join(
            WorkspaceEntity, CollectionEntity.workspace_id == WorkspaceEntity.id
        )
        stmt = stmt.join(
            WorkspaceEntity, CollectionEntity.workspace_id == WorkspaceEntity.id
        )
        if user is None:
            cond = WorkspaceEntity.is_demo_public.is_(True)
        else:
            cond = or_(
                WorkspaceEntity.owner_id == user.id,
                WorkspaceEntity.is_demo_public.is_(True),
            )
        count_stmt = count_stmt.where(cond)
        stmt = stmt.where(cond)

    total = int((await db.execute(count_stmt)).scalar_one() or 0)
    stmt = stmt.order_by(CollectionEntity.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    collections = res.scalars().all()
    _set_pagination_headers(response, total, limit, offset, len(collections))
    return [
        {
            "id": c.id,
            "workspace_id": c.workspace_id,
            "name": c.name,
            "description": c.description,
            "version": int(c.version or 1),
        }
        for c in collections
    ]

MAX_UPLOAD_SIZE = 25 * 1024 * 1024  # 25 MB
MAX_BATCH_TOTAL_BYTES = 100 * 1024 * 1024  # 100 MB per batch
MAX_PARSE_TIMEOUT_SECONDS = 60.0
ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".md", ".markdown", ".txt", ".docx"}

def _sanitize_upload_filename(raw_filename: str, suffix: str) -> str:
    base_name = Path(raw_filename).name
    safe_filename = re.sub(r"[^\w\-.]", "_", base_name).strip("._")
    if not safe_filename:
        return f"document{suffix}"
    if safe_filename.lower().endswith(suffix):
        stem = safe_filename[: -len(suffix)]
    else:
        stem = safe_filename
    stem = stem[:120].strip("._") or "document"
    return f"{stem}{suffix}"


async def _ingest_validated_file(
    db: AsyncSession,
    collection_id: str,
    safe_filename: str,
    canonical_mime: str,
    content: bytes,
    *,
    bump_version: bool = True,
    on_stage: Optional[Any] = None,
) -> dict:
    file_id = str(uuid.uuid4())
    target_filename = f"{file_id}_{safe_filename}"
    saved_path = (settings.uploads_dir / target_filename).resolve()
    uploads_dir_resolved = settings.uploads_dir.resolve()
    try:
        saved_path.relative_to(uploads_dir_resolved)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path or path traversal detected.")

    content_hash = DocumentIngestionService.compute_hash(content)
    dup_stmt = select(DocumentEntity).where(
        DocumentEntity.collection_id == collection_id,
        DocumentEntity.content_hash == content_hash,
    )
    if (await db.execute(dup_stmt)).scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="Document with identical content already exists in this collection",
        )

    saved_path.write_bytes(content)
    try:
        try:
            chunks, word_count = await asyncio.wait_for(
                asyncio.to_thread(
                    DocumentIngestionService.parse_and_chunk, saved_path, safe_filename
                ),
                timeout=MAX_PARSE_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            raise HTTPException(
                status_code=400,
                detail="Document parsing timed out.",
            )
        if on_stage is not None:
            await on_stage("embedding", len(chunks))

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
            mime_type=canonical_mime,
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
            db.add(
                ChunkEntity(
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
            )

        if bump_version:
            await QueryCacheService.bump_collection_version(db, collection_id)
        await db.commit()
    except (ValueError, zipfile.BadZipFile, ET.ParseError, DefusedXmlException) as parse_err:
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
        "chunk_count": len(chunks),
    }


@api_router.post("/collections/{collection_id}/upload")
async def upload_document(
    collection_id: str,
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    enforce_rate_limit(
        request,
        response,
        scope="uploads",
        subject=user.id if not user.is_admin else get_client_ip(request),
        limit=settings.rate_limit_uploads_per_hour,
        window_seconds=3600,
        detail="Upload rate limit reached for this hour. Please try again later.",
    )

    raw_filename = file.filename or "document.txt"
    suffix = Path(raw_filename).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Allowed formats: .pdf, .md, .markdown, .txt, .docx"
        )

    safe_filename = _sanitize_upload_filename(raw_filename, suffix)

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
    return await _ingest_validated_file(
        db, collection_id, safe_filename, canonical_mime, content, bump_version=True
    )


@api_router.post("/collections/{collection_id}/upload-batch", status_code=202)
async def upload_documents_batch(
    collection_id: str,
    request: Request,
    response: Response,
    files: List[UploadFile] = File(...),
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    if not files or len(files) > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Batch upload requires between 1 and {MAX_BATCH_FILES} files.",
        )

    enforce_rate_limit(
        request,
        response,
        scope="uploads",
        subject=user.id if not user.is_admin else get_client_ip(request),
        limit=settings.rate_limit_uploads_per_hour,
        window_seconds=3600,
        cost=len(files),
        detail="Upload rate limit reached for this hour. Please try again later.",
    )

    if (
        settings.auth_mode == "multiuser"
        and not user.is_admin
        and batch_upload_manager.active_batch_count_for_user(user.id) >= 1
    ):
        raise HTTPException(
            status_code=429,
            detail="You already have an active batch upload. Please wait for it to finish.",
        )

    if not batch_upload_manager.try_reserve_slot():
        raise HTTPException(
            status_code=429,
            detail="Too many concurrent batch uploads active. Please wait for one to finish.",
        )

    stage_dir = Path(tempfile.mkdtemp(prefix="batch_stage_", dir=str(settings.uploads_dir.parent)))
    prepared: List[dict] = []
    filenames: List[str] = []
    chunk_size = 1024 * 1024
    batch_total_bytes = 0
    batch_created = False

    try:
        for idx, up_file in enumerate(files):
            raw_name = up_file.filename or f"document_{idx + 1}.txt"
            suffix = Path(raw_name).suffix.lower()
            safe_name = (
                _sanitize_upload_filename(raw_name, suffix)
                if suffix
                else (re.sub(r"[^\w\-.]", "_", Path(raw_name).name)[:120].strip("._") or f"document_{idx + 1}")
            )
            filenames.append(safe_name or f"document_{idx + 1}")

            if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
                prepared.append({
                    "index": idx,
                    "filename": filenames[-1],
                    "error": f"Unsupported file type '{suffix}'.",
                })
                continue

            if batch_total_bytes >= MAX_BATCH_TOTAL_BYTES:
                prepared.append({
                    "index": idx,
                    "filename": filenames[-1],
                    "error": "Batch exceeds maximum combined upload size (100 MB).",
                })
                continue

            staged_path = stage_dir / f"{idx:03d}.bin"
            total_bytes = 0
            too_large = False
            batch_too_large = False
            head_bytes = bytearray()
            with staged_path.open("wb") as out_f:
                while True:
                    chunk = await up_file.read(chunk_size)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > MAX_UPLOAD_SIZE:
                        too_large = True
                        break
                    if batch_total_bytes + total_bytes > MAX_BATCH_TOTAL_BYTES:
                        batch_too_large = True
                        break
                    if len(head_bytes) < 64:
                        head_bytes.extend(chunk[: 64 - len(head_bytes)])
                    out_f.write(chunk)

            if too_large:
                staged_path.unlink(missing_ok=True)
                prepared.append({
                    "index": idx,
                    "filename": filenames[-1],
                    "error": "File exceeds maximum allowed upload size (25 MB).",
                })
                continue
            if batch_too_large:
                staged_path.unlink(missing_ok=True)
                prepared.append({
                    "index": idx,
                    "filename": filenames[-1],
                    "error": "Batch exceeds maximum combined upload size (100 MB).",
                })
                continue
            if total_bytes == 0:
                staged_path.unlink(missing_ok=True)
                prepared.append({
                    "index": idx,
                    "filename": filenames[-1],
                    "error": "Uploaded file is empty.",
                })
                continue

            content_for_check = staged_path.read_bytes() if suffix not in (".pdf", ".docx") else bytes(head_bytes)
            try:
                canonical_mime = _validate_upload_content(suffix, content_for_check)
            except HTTPException as exc:
                staged_path.unlink(missing_ok=True)
                prepared.append({
                    "index": idx,
                    "filename": filenames[-1],
                    "error": str(exc.detail),
                })
                continue

            batch_total_bytes += total_bytes
            prepared.append({
                "index": idx,
                "filename": filenames[-1],
                "mime_type": canonical_mime,
                "staged_path": staged_path,
            })

        job = batch_upload_manager.create_batch(
            collection_id,
            filenames,
            from_reservation=True,
            owner_user_id=user.id,
        )
        batch_created = True
        batch_id = job["batch_id"]
    finally:
        if not batch_created:
            batch_upload_manager.release_slot()
            shutil.rmtree(stage_dir, ignore_errors=True)

    async def _run_batch():
        succeeded = 0
        new_version: Optional[int] = None
        try:
            async with AsyncSessionLocal() as session:
                for item in prepared:
                    idx = item["index"]
                    fname = item["filename"]
                    if "error" in item:
                        entry = batch_upload_manager.mark_file(
                            batch_id, idx, "failed", error=item["error"]
                        )
                        await batch_upload_manager.emit(batch_id, "file_failed", entry or {"index": idx, "filename": fname, "error": item["error"]})
                        continue

                    entry = batch_upload_manager.mark_file(batch_id, idx, "parsing")
                    await batch_upload_manager.emit(batch_id, "file_started", entry or {"index": idx, "filename": fname, "status": "parsing"})

                    async def _on_stage(stage_name: str, chunk_count: int):
                        if stage_name == "embedding":
                            st_entry = batch_upload_manager.mark_file(
                                batch_id, idx, "embedding", chunk_count=chunk_count
                            )
                            await batch_upload_manager.emit(
                                batch_id, "file_embedding", st_entry or {"index": idx, "filename": fname, "status": "embedding", "chunk_count": chunk_count}
                            )

                    staged_path: Path = item["staged_path"]
                    try:
                        file_bytes = staged_path.read_bytes()
                        result = await _ingest_validated_file(
                            session,
                            collection_id,
                            fname,
                            item["mime_type"],
                            file_bytes,
                            bump_version=False,
                            on_stage=_on_stage,
                        )
                        del file_bytes
                        succeeded += 1
                        done_entry = batch_upload_manager.mark_file(
                            batch_id,
                            idx,
                            "completed",
                            document_id=result["document_id"],
                            chunk_count=result["chunk_count"],
                            word_count=result["word_count"],
                        )
                        await batch_upload_manager.emit(batch_id, "file_completed", done_entry or {"index": idx, "filename": fname, **result})
                    except HTTPException as http_exc:
                        if http_exc.status_code == 409:
                            dup_entry = batch_upload_manager.mark_file(
                                batch_id, idx, "duplicate", error=str(http_exc.detail)
                            )
                            await batch_upload_manager.emit(batch_id, "file_duplicate", dup_entry or {"index": idx, "filename": fname, "error": str(http_exc.detail)})
                        else:
                            fail_entry = batch_upload_manager.mark_file(
                                batch_id, idx, "failed", error=str(http_exc.detail)
                            )
                            await batch_upload_manager.emit(batch_id, "file_failed", fail_entry or {"index": idx, "filename": fname, "error": str(http_exc.detail)})
                    except Exception as exc:
                        logger.warning("Batch upload error on %s: %s", fname, type(exc).__name__)
                        fail_entry = batch_upload_manager.mark_file(
                            batch_id, idx, "failed", error="Unexpected error while indexing file."
                        )
                        await batch_upload_manager.emit(batch_id, "file_failed", fail_entry or {"index": idx, "filename": fname, "error": "Unexpected error while indexing file."})
                    finally:
                        try:
                            staged_path.unlink(missing_ok=True)
                        except OSError:
                            pass

                if succeeded > 0:
                    new_version = await QueryCacheService.bump_collection_version(session, collection_id)
                    await session.commit()
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
            final_snapshot = batch_upload_manager.get_batch(batch_id) or {"batch_id": batch_id}
            if new_version is not None:
                final_snapshot["collection_version"] = new_version
            await batch_upload_manager.emit(batch_id, "batch_completed", final_snapshot)

    asyncio.create_task(_run_batch())
    return batch_upload_manager.get_batch(batch_id)


@api_router.get("/uploads/batches/{batch_id}")
async def get_batch_upload_status(
    batch_id: str,
    user: AuthUser = Depends(require_user),
):
    job = batch_upload_manager.get_batch(batch_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Batch upload job not found")
    if settings.auth_mode == "multiuser" and not user.is_admin and job.get("owner_user_id") != user.id:
        raise HTTPException(status_code=403, detail="Access to this batch upload is denied.")
    return job


@api_router.get("/uploads/batches/{batch_id}/stream")
async def stream_batch_upload(
    batch_id: str,
    user: AuthUser = Depends(require_user),
):
    job = batch_upload_manager.get_batch(batch_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Batch upload job not found")
    if settings.auth_mode == "multiuser" and not user.is_admin and job.get("owner_user_id") != user.id:
        raise HTTPException(status_code=403, detail="Access to this batch upload is denied.")

    q = batch_upload_manager.get_stream(batch_id)
    if q is None or (job.get("status") == "completed" and q.empty()):
        async def immediate_done():
            payload = json.dumps({"event": "batch_completed", "data": job})
            yield f"data: {payload}\n\n"
        return StreamingResponse(
            immediate_done(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    async def event_generator():
        try:
            while True:
                try:
                    event_type, sse_chunk = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield sse_chunk
                if event_type in BATCH_TERMINAL_EVENTS:
                    break
        finally:
            batch_upload_manager.close_stream(batch_id)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

class IngestUrlRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


@api_router.post("/collections/{collection_id}/ingest-url")
async def ingest_url_document(
    collection_id: str,
    req: IngestUrlRequest,
    request: Request,
    response: Response,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    enforce_rate_limit(
        request,
        response,
        scope="uploads",
        subject=user.id if not user.is_admin else get_client_ip(request),
        limit=settings.rate_limit_uploads_per_hour,
        window_seconds=3600,
        detail="Upload rate limit reached for this hour. Please try again later.",
    )

    clean_url = (req.url or "").strip()
    try:
        parsed_ingest_url = urlparse(clean_url)
    except Exception:
        parsed_ingest_url = None
    if (
        not clean_url
        or parsed_ingest_url is None
        or parsed_ingest_url.username is not None
        or parsed_ingest_url.password is not None
        or not await WebSearchService.is_safe_public_url_async(clean_url)
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid or disallowed URL. Provide a public http:// or https:// URL without embedded credentials.",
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

    await QueryCacheService.bump_collection_version(db, collection_id)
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
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=False)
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
    collection_id: str,
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=False)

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
async def reindex_collection(
    collection_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    enforce_rate_limit(
        request,
        response,
        scope="reindex",
        subject=user.id if not user.is_admin else get_client_ip(request),
        limit=settings.rate_limit_reindex_per_hour,
        window_seconds=3600,
        detail="Re-index rate limit reached for this hour. Please try again later.",
    )
    if collection_id in _active_reindex_collections:
        raise HTTPException(
            status_code=409,
            detail="This collection is already being re-indexed. Please wait.",
        )
    _active_reindex_collections.add(collection_id)
    try:
        return await _perform_reindex_collection(collection_id, db)
    finally:
        _active_reindex_collections.discard(collection_id)


async def _perform_reindex_collection(collection_id: str, db: AsyncSession) -> dict:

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

    if chunks:
        await QueryCacheService.bump_collection_version(db, collection_id)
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


@api_router.get("/documents/{document_id}/preview")
async def get_document_preview(
    document_id: str,
    locator: Optional[str] = Query(default=None, max_length=300),
    section_offset: int = Query(0, ge=0),
    section_limit: int = Query(100, ge=1, le=200),
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    doc, _, _ = await authorize_document(db, document_id, user, write=False)

    chunks = (
        await db.execute(
            select(ChunkEntity)
            .where(ChunkEntity.document_id == document_id)
            .order_by(ChunkEntity.chunk_index.asc())
        )
    ).scalars().all()

    return await asyncio.to_thread(
        build_document_preview,
        doc,
        list(chunks),
        locator=locator,
        section_offset=section_offset,
        section_limit=section_limit,
    )


@api_router.delete("/documents/{document_id}")
async def delete_document(
    document_id: str,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    doc, _, _ = await authorize_document(db, document_id, user, write=True)

    doc_filename = doc.filename
    doc_mime = doc.mime_type

    invalidated_memories = await MemoryService.invalidate_for_document(
        db, doc.collection_id, document_id
    )
    await db.delete(doc)
    await QueryCacheService.bump_collection_version(db, doc.collection_id)
    await db.commit()

    # Remove physical file from uploads directory AFTER DB commit succeeds
    if doc_mime != "text/html":
        try:
            uploads_root = settings.uploads_dir.resolve()
            saved_path = (uploads_root / f"{document_id}_{doc_filename}").resolve()
            saved_path.relative_to(uploads_root)
            if saved_path.exists():
                saved_path.unlink()
        except Exception as e:
            logger.warning(f"Failed to remove uploaded file {document_id}_{doc_filename}: {e}")

    return {
        "status": "success",
        "deleted_document_id": document_id,
        "invalidated_memories": invalidated_memories,
    }


@api_router.get("/collections/{collection_id}/cache/stats")
async def get_collection_cache_stats(
    collection_id: str,
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=False)
    return await QueryCacheService.get_stats(db, collection_id)


@api_router.delete("/collections/{collection_id}/cache")
async def clear_collection_cache(
    collection_id: str,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    deleted_count = await QueryCacheService.clear(db, collection_id)
    await db.commit()
    return {"status": "success", "deleted_entries": deleted_count}


@api_router.get("/collections/{collection_id}/graph")
async def get_collection_graph(
    collection_id: str,
    q: Optional[str] = Query(default=None, max_length=500),
    limit: int = Query(200, ge=1, le=600),
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=False)
    return await GraphMemoryService.get_collection_graph(
        db, collection_id, query=q, limit=limit
    )


@api_router.delete("/collections/{collection_id}/graph")
async def clear_collection_graph(
    collection_id: str,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    deleted_edges = await GraphMemoryService.clear_collection_graph(db, collection_id)
    await db.commit()
    return {"status": "success", "deleted_edges": deleted_edges}


@api_router.get("/collections/{collection_id}/memories")
async def list_collection_memories(
    collection_id: str,
    limit: int = Query(100, ge=1, le=500),
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=False)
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
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
    deleted = await MemoryService.delete_memory(db, collection_id, memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory entry not found")
    await db.commit()
    return {"status": "success", "deleted_memory_id": memory_id}


@api_router.delete("/collections/{collection_id}/memories")
async def clear_collection_memories(
    collection_id: str,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=True)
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
async def start_research_run(
    req: ResearchRunRequest,
    request: Request,
    response: Response,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    collection, _ = await authorize_collection(db, req.collection_id, user, write=True)
    if (
        settings.auth_mode == "multiuser"
        and user.is_guest
        and req.enable_web_search
        and not settings.allow_guest_web_search
    ):
        raise HTTPException(
            status_code=403,
            detail="Live web search is disabled in guest sandboxes.",
        )
    enforce_rate_limit(
        request,
        response,
        scope="runs",
        subject=user.id if not user.is_admin else get_client_ip(request),
        limit=settings.rate_limit_runs_per_hour,
        window_seconds=3600,
        detail="Research run rate limit reached for this hour. Please wait before running another investigation.",
    )

    collection_version = int(collection.version or 1)
    active_mode = settings.app_mode
    active_model = settings.active_llm_model
    cacheable = QueryCacheService.is_cacheable_request(req)
    cache_key = (
        QueryCacheService.compute_cache_key(
            collection_id=req.collection_id,
            collection_version=collection_version,
            question=req.question,
            mode=req.mode,
            execution_mode=active_mode,
            model=active_model,
            compare_with_single_agent=req.compare_with_single_agent,
        )
        if cacheable
        else None
    )

    run_id = f"run_{uuid.uuid4().hex[:16]}"
    if cacheable and cache_key:
        t_lookup = time.perf_counter()
        cached_report = await QueryCacheService.lookup(
            db, req.collection_id, collection_version, cache_key
        )
        if cached_report is not None:
            elapsed_ms = max(1, int((time.perf_counter() - t_lookup) * 1000))
            hit_metrics = cached_report.metrics.model_copy(
                update={
                    "duration_ms": elapsed_ms,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "estimated_cost_usd": 0.0,
                }
            )
            hit_report = cached_report.model_copy(
                update={
                    "run_id": run_id,
                    "metrics": hit_metrics,
                    "cached": True,
                    "cache_collection_version": collection_version,
                }
            )
            db.add(
                ResearchRunEntity(
                    id=run_id,
                    collection_id=req.collection_id,
                    question=req.question,
                    status="completed",
                    report_json=hit_report.model_dump_json(),
                    metrics_json=hit_report.metrics.model_dump_json(),
                )
            )
            await db.commit()
            sse_manager.create_stream(run_id, active_run_ids=set(_active_run_tasks.keys()))
            await sse_manager.emit(
                run_id,
                "cache_hit",
                {
                    "collection_version": collection_version,
                    "cache_key": cache_key[:12],
                    "duration_ms": elapsed_ms,
                },
            )
            await sse_manager.emit(
                run_id,
                "run_completed",
                {"report": hit_report.model_dump(), "cached": True},
            )
            return {"run_id": run_id, "status": "completed", "cached": True}

    # Prune completed tasks and enforce concurrency limits (per-user & global, with admin reserve)
    finished_ids = [rid for rid, t in _active_run_tasks.items() if t.done()]
    for rid in finished_ids:
        _active_run_tasks.pop(rid, None)
        _active_run_owners.pop(rid, None)
        _active_run_collections.pop(rid, None)
    if settings.auth_mode == "multiuser" and not user.is_admin:
        user_active = sum(1 for owner in _active_run_owners.values() if owner == user.id)
        if user_active >= 1:
            raise HTTPException(
                status_code=429,
                detail="You already have an active research run. Please wait for it to finish.",
            )
        if len(_active_run_tasks) >= MAX_CONCURRENT_RUNS:
            raise HTTPException(
                status_code=429,
                detail="Too many concurrent research runs active. Please wait for a run to finish.",
            )
    elif len(_active_run_tasks) >= (MAX_CONCURRENT_RUNS + (1 if settings.auth_mode == "multiuser" else 0)):
        raise HTTPException(
            status_code=429,
            detail="Too many concurrent research runs active. Please wait for a run to finish.",
        )

    stream_q = sse_manager.create_stream(run_id, active_run_ids=set(_active_run_tasks.keys()))
    _active_run_owners[run_id] = user.id
    _active_run_collections[run_id] = req.collection_id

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
                await session.flush()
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
                if cacheable and cache_key and report.answer_markdown:
                    try:
                        await QueryCacheService.store(
                            session,
                            req.collection_id,
                            collection_version,
                            cache_key,
                            req.question,
                            req.mode,
                            active_model,
                            report,
                        )
                    except Exception as cache_err:
                        logger.warning(
                            "Failed to store query cache for run %s: %s",
                            run_id,
                            cache_err,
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
            _active_run_owners.pop(run_id, None)
            _active_run_collections.pop(run_id, None)

    task = asyncio.create_task(background_task())
    _active_run_tasks[run_id] = task
    return {"run_id": run_id, "status": "running"}


@api_router.post("/research/runs/{run_id}/cancel")
async def cancel_research_run(
    run_id: str,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    owner_id = _active_run_owners.get(run_id)
    if settings.auth_mode == "multiuser" and not user.is_admin:
        if owner_id is not None:
            if owner_id != user.id:
                raise HTTPException(status_code=403, detail="Access to this research run is denied.")
        else:
            await authorize_run(db, run_id, user, write=True)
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
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    await authorize_collection(db, collection_id, user, write=False)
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
async def delete_research_run(
    run_id: str,
    user: AuthUser = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    run, _, _ = await authorize_run(db, run_id, user, write=True)
    await db.execute(
        update(CollectionMemoryEntity)
        .where(CollectionMemoryEntity.source_run_id == run_id)
        .values(source_run_id=None)
    )
    await db.delete(run)
    await db.commit()
    return {"status": "success", "deleted_run_id": run_id}

@api_router.get("/research/stream/{run_id}")
async def stream_research_events(
    run_id: str,
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    if settings.auth_mode == "multiuser":
        if user is None:
            raise HTTPException(
                status_code=401,
                detail="Authentication required to subscribe to live research streams.",
            )
        owner_id = _active_run_owners.get(run_id)
        if owner_id is not None:
            if not user.is_admin and owner_id != user.id:
                raise HTTPException(status_code=403, detail="Access to this research stream is denied.")
        else:
            await authorize_run(db, run_id, user, write=True)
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
            if run_id not in _active_run_tasks:
                _active_run_owners.pop(run_id, None)
                _active_run_collections.pop(run_id, None)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@api_router.get("/research/runs/{run_id}")
async def get_research_run(
    run_id: str,
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    run, _, _ = await authorize_run(db, run_id, user, write=False)
    payload = json.loads(run.report_json or "{}")
    if run.status != "completed":
        return {"run_id": run.id, "status": run.status, **payload}
    return payload


@api_router.get("/research/runs/{run_id}/spans")
async def get_research_run_spans(
    run_id: str,
    user: Optional[AuthUser] = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    run, _, _ = await authorize_run(db, run_id, user, write=False)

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
async def health_check(user: Optional[AuthUser] = Depends(get_optional_user)):
    is_local_llm = settings.app_mode == "offline" or (
        settings.app_mode == "openai_compatible"
        and is_local_endpoint_url(settings.openai_compat_base_url)
    )
    show_internals = settings.auth_mode == "local" or (user is not None and user.is_admin)
    return {
        "status": "healthy",
        "app_name": settings.app_name,
        "app_mode": settings.app_mode,
        "auth_mode": settings.auth_mode,
        "llm_model": settings.active_llm_model,
        "is_local_llm": is_local_llm,
        "circuit_breakers": (
            circuit_registry.snapshot(settings.llm_circuit_cooldown_seconds)
            if show_internals
            else {}
        ),
    }

class SettingsUpdateRequest(BaseModel):
    app_mode: Optional[str] = Field(default=None, max_length=32)
    gemini_api_key: Optional[str] = Field(default=None, max_length=256)
    tavily_api_key: Optional[str] = Field(default=None, max_length=256)
    clear_gemini_key: bool = False
    clear_tavily_key: bool = False
    local_llm_model: Optional[str] = Field(default=None, max_length=128)
    online_llm_model: Optional[str] = Field(default=None, max_length=128)
    openai_compat_base_url: Optional[str] = Field(default=None, max_length=512)
    openai_compat_api_key: Optional[str] = Field(default=None, max_length=256)
    clear_openai_compat_key: bool = False
    openai_compat_model: Optional[str] = Field(default=None, max_length=128)
    openai_compat_embedding_model: Optional[str] = Field(default=None, max_length=128)

from app.services.secrets import SecretStore

@api_router.get("/settings")
async def get_settings(admin: AuthUser = Depends(require_admin)):
    return {
        "app_mode": settings.app_mode,
        "has_gemini_key": bool(settings.gemini_api_key and settings.gemini_api_key.strip()),
        "has_tavily_key": bool(settings.tavily_api_key and settings.tavily_api_key.strip()),
        "local_llm_model": settings.local_llm_model,
        "online_llm_model": settings.online_llm_model,
        "openai_compat_base_url": settings.openai_compat_base_url,
        "has_openai_compat_key": bool(
            settings.openai_compat_api_key and settings.openai_compat_api_key.strip()
        ),
        "openai_compat_model": settings.openai_compat_model,
        "openai_compat_embedding_model": settings.openai_compat_embedding_model,
        "secret_storage_backend": SecretStore.active_backend(
            use_os_keyring=settings.use_os_keyring
        ),
        "debug_mode": settings.debug,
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
            replaced = False
            last_err: Optional[OSError] = None
            for attempt in range(6):
                try:
                    os.replace(tmp_name, env_path)
                    replaced = True
                    break
                except (PermissionError, OSError) as exc:
                    last_err = exc
                    time.sleep(0.02 * (attempt + 1))
            if not replaced:
                # Windows AV/watcher transient lock fallback under _env_write_lock
                logger.warning(
                    "os.replace on %s failed after retries (%s); falling back to direct write.",
                    env_path.name,
                    last_err,
                )
                env_path.write_text(payload, encoding="utf-8")
                if os.name == "posix":
                    try:
                        os.chmod(env_path, 0o600)
                    except OSError:
                        pass
        finally:
            try:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            except OSError:
                pass

@api_router.post("/settings")
async def update_settings(
    req: SettingsUpdateRequest,
    admin: AuthUser = Depends(require_admin),
):
    # Validate ALL fields into locals before mutating global settings (atomic update)
    new_mode: Optional[str] = None
    new_gemini: Optional[str] = None
    new_tavily: Optional[str] = None
    new_local_model: Optional[str] = None
    new_online_model: Optional[str] = None
    new_compat_base_url: Optional[str] = None
    new_compat_api_key: Optional[str] = None
    new_compat_model: Optional[str] = None
    new_compat_embed_model: Optional[str] = None
    reset_cache = False

    if req.app_mode is not None:
        cleaned_mode = sanitize_config_str(req.app_mode)
        if cleaned_mode in ("online", "offline", "openai_compatible"):
            new_mode = cleaned_mode
            reset_cache = True
        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid app_mode. Must be 'online', 'offline', or 'openai_compatible'.",
            )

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

    if req.openai_compat_base_url is not None:
        raw_url = req.openai_compat_base_url
        if re.search(r"[\x00-\x1f\x7f\x85\u2028\u2029]", raw_url):
            raise HTTPException(status_code=400, detail="Invalid openai_compat_base_url format.")
        try:
            new_compat_base_url = validate_openai_compat_base_url(raw_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        reset_cache = True

    if (
        req.openai_compat_api_key is not None
        and "..." not in req.openai_compat_api_key
        and "***" not in req.openai_compat_api_key
    ):
        cleaned_compat_key = sanitize_config_str(req.openai_compat_api_key)
        if cleaned_compat_key:
            if not re.fullmatch(r"[a-zA-Z0-9_\-.:]+", cleaned_compat_key):
                raise HTTPException(status_code=400, detail="Invalid OpenAI-compatible API key format.")
            new_compat_api_key = cleaned_compat_key
            reset_cache = True

    if req.openai_compat_model is not None:
        cleaned_compat_model = sanitize_config_str(req.openai_compat_model)
        if cleaned_compat_model and not re.fullmatch(r"[a-zA-Z0-9_.:\-/]+", cleaned_compat_model):
            raise HTTPException(
                status_code=400,
                detail="Invalid openai_compat_model identifier. Only alphanumeric, colon, dash, underscore, slash, and dot characters allowed.",
            )
        new_compat_model = cleaned_compat_model
        reset_cache = True

    if req.openai_compat_embedding_model is not None:
        cleaned_compat_embed = sanitize_config_str(req.openai_compat_embedding_model)
        if cleaned_compat_embed and not re.fullmatch(r"[a-zA-Z0-9_.:\-/]+", cleaned_compat_embed):
            raise HTTPException(
                status_code=400,
                detail="Invalid openai_compat_embedding_model identifier.",
            )
        new_compat_embed_model = cleaned_compat_embed

    # Apply validated updates under async lock to avoid interleaving settings/keyring/env writes
    async with _settings_lock:
        origin_changed = (
            new_compat_base_url is not None
            and normalize_url_origin(new_compat_base_url)
            != normalize_url_origin(settings.openai_compat_base_url)
        )
        clear_compat_due_to_origin_change = origin_changed and new_compat_api_key is None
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
        if new_compat_base_url is not None:
            settings.openai_compat_base_url = new_compat_base_url
        if req.clear_openai_compat_key or clear_compat_due_to_origin_change:
            settings.openai_compat_api_key = ""
            reset_cache = True
        elif new_compat_api_key is not None:
            settings.openai_compat_api_key = new_compat_api_key
        if new_compat_model is not None:
            settings.openai_compat_model = new_compat_model
        if new_compat_embed_model is not None:
            settings.openai_compat_embedding_model = new_compat_embed_model

        if reset_cache:
            LLMClient.reset_model_cache()

        # Persist secrets to OS keyring when enabled/available and scrub plaintext from .env.
        # Otherwise fall back gracefully to .env (e.g. headless Docker/CI).
        env_secret_values = {}
        for env_key, attr_value, clear_flag in (
            ("GEMINI_API_KEY", settings.gemini_api_key, req.clear_gemini_key),
            ("TAVILY_API_KEY", settings.tavily_api_key, req.clear_tavily_key),
            (
                "OPENAI_COMPAT_API_KEY",
                settings.openai_compat_api_key,
                req.clear_openai_compat_key or clear_compat_due_to_origin_change,
            ),
        ):
            if clear_flag or not attr_value:
                SecretStore.delete_secret(env_key, use_os_keyring=settings.use_os_keyring)
                env_secret_values[env_key] = ""
            else:
                stored_in_keyring = SecretStore.set_secret(
                    env_key, attr_value, use_os_keyring=settings.use_os_keyring
                )
                env_secret_values[env_key] = "" if stored_in_keyring else attr_value

        # Persist in-place safely without CRLF injection
        env_path = settings.env_file_path
        update_env_file(env_path, {
            "APP_MODE": settings.app_mode,
            "GEMINI_API_KEY": env_secret_values["GEMINI_API_KEY"],
            "TAVILY_API_KEY": env_secret_values["TAVILY_API_KEY"],
            "ONLINE_LLM_MODEL": settings.online_llm_model,
            "OLLAMA_BASE_URL": settings.ollama_base_url,
            "LOCAL_LLM_MODEL": settings.local_llm_model,
            "LOCAL_EMBEDDING_MODEL": settings.local_embedding_model,
            "OPENAI_COMPAT_BASE_URL": settings.openai_compat_base_url,
            "OPENAI_COMPAT_API_KEY": env_secret_values["OPENAI_COMPAT_API_KEY"],
            "OPENAI_COMPAT_MODEL": settings.openai_compat_model,
            "OPENAI_COMPAT_EMBEDDING_MODEL": settings.openai_compat_embedding_model,
        })

    return {
        "status": "success",
        "app_mode": settings.app_mode,
        "llm_model": settings.active_llm_model,
        "secret_storage_backend": SecretStore.active_backend(
            use_os_keyring=settings.use_os_keyring
        ),
    }


class VerifyOpenAICompatRequest(BaseModel):
    base_url: Optional[str] = Field(default=None, max_length=512)
    api_key: Optional[str] = Field(default=None, max_length=256)
    model: Optional[str] = Field(default=None, max_length=128)


@api_router.post("/settings/verify-openai-compat")
async def verify_openai_compat_endpoint(
    req: VerifyOpenAICompatRequest,
    admin: AuthUser = Depends(require_admin),
):
    raw_url = (req.base_url if req.base_url is not None and req.base_url.strip() else settings.openai_compat_base_url).strip()
    if not raw_url:
        return {"valid": False, "error": "Please enter an OpenAI-compatible Base URL (e.g. http://localhost:1234/v1)."}
    try:
        base_url = validate_openai_compat_base_url(raw_url)
    except ValueError as exc:
        return {"valid": False, "error": str(exc)}

    provided_key = (req.api_key or "").strip()
    using_saved_key = not provided_key or "..." in provided_key or "***" in provided_key
    same_saved_origin = (
        bool(settings.openai_compat_base_url)
        and normalize_url_origin(base_url) == normalize_url_origin(settings.openai_compat_base_url)
    )
    if using_saved_key:
        key_to_use = settings.openai_compat_api_key if same_saved_origin else ""
    else:
        key_to_use = provided_key
    target_model = (req.model or settings.openai_compat_model or "").strip()
    safe_base_url = strip_url_userinfo(base_url)

    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if key_to_use:
        headers["Authorization"] = f"Bearer {key_to_use}"

    try:
        async with httpx.AsyncClient(
            timeout=6.0,
            trust_env=False,
            transport=PinnedOpenAICompatHTTPTransport(),
        ) as client:
            resp = await client.get(f"{base_url}/models", headers=headers)
            if resp.status_code in (401, 403):
                return {"valid": False, "error": f"Endpoint rejected the API key (HTTP {resp.status_code})."}
            if resp.status_code in (404, 405):
                # Some servers omit /models — try a tiny chat ping if a model is provided
                if not target_model:
                    return {
                        "valid": True,
                        "message": f"Connected to {safe_base_url} (server does not expose /models; enter a model ID manually).",
                        "available_models": [],
                        "model_found": None,
                    }
                ping = await client.post(
                    f"{base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": target_model,
                        "messages": [{"role": "user", "content": "ping"}],
                        "max_tokens": 1,
                        "stream": False,
                    },
                )
                if ping.status_code in (401, 403):
                    return {"valid": False, "error": f"Endpoint rejected the API key (HTTP {ping.status_code})."}
                if ping.status_code < 400:
                    return {
                        "valid": True,
                        "message": f"Connected to {safe_base_url} • '{target_model}' responded!",
                        "available_models": [],
                        "model_found": True,
                    }
                return {"valid": False, "error": f"Endpoint returned HTTP {ping.status_code} for model '{target_model}'."}
            resp.raise_for_status()
            if len(resp.content) > 512 * 1024:
                return {"valid": False, "error": "Endpoint /models response exceeded maximum allowed size."}
            data = resp.json()
            raw_models = data.get("data") if isinstance(data, dict) else []
            available = [
                str(m.get("id"))
                for m in (raw_models or [])
                if isinstance(m, dict) and m.get("id")
            ][:40]
            model_found = (target_model in available) if (target_model and available) else None
            msg = f"Connected! Discovered {len(available)} model(s) at {safe_base_url}."
            if target_model and model_found is True:
                msg = f"Connected! Model '{target_model}' is available ({len(available)} total)."
            elif target_model and model_found is False:
                msg = f"Connected ({len(available)} models found), but '{target_model}' was not listed."
            return {
                "valid": True,
                "message": msg,
                "available_models": available,
                "model_found": model_found,
            }
    except httpx.TimeoutException:
        return {"valid": False, "error": f"Timed out connecting to {safe_base_url}."}
    except Exception as e:
        logger.warning("OpenAI-compatible endpoint verification failed (%s)", type(e).__name__)
        return {"valid": False, "error": f"Could not reach endpoint at {safe_base_url}. Ensure the server is running and URL includes /v1."}


class VerifyKeyRequest(BaseModel):
    key: Optional[str] = Field(default=None, max_length=256)


@api_router.post("/settings/verify-gemini")
async def verify_gemini_key(
    req: VerifyKeyRequest,
    admin: AuthUser = Depends(require_admin),
):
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

        await client.aio.models.generate_content(model=chosen, contents="Ping")
        return {
            "valid": True,
            "message": f"API Key is valid and active! (Connected to {chosen})",
            "detected_model": chosen,
        }
    except Exception as e:
        logger.warning("Gemini key verification failed (%s)", type(e).__name__)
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
    admin: AuthUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Wipes all documents, chunks, runs, collections and recreates a clean workspace."""
    if req.confirm_phrase != "CONFIRM_PERMANENT_RESET":
        raise HTTPException(
            status_code=400,
            detail="Confirmation phrase mismatch. Please provide 'CONFIRM_PERMANENT_RESET' to perform a data wipe."
        )
    try:
        # Cancel and await any in-flight research tasks before wiping database tables
        tasks_to_await: List[asyncio.Task] = []
        for rid, task in list(_active_run_tasks.items()):
            if not task.done():
                task.cancel()
                tasks_to_await.append(task)
        if tasks_to_await:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks_to_await, return_exceptions=True),
                    timeout=5.0,
                )
            except asyncio.TimeoutError:
                pass
        _active_run_tasks.clear()
        _active_run_owners.clear()
        _active_run_collections.clear()

        # Delete from all tables in proper order (remove guest users/sessions; preserve admins/users)
        await db.execute(delete(ChunkEntity))
        await db.execute(delete(DocumentEntity))
        await db.execute(delete(MemoryEdgeEntity))
        await db.execute(delete(CollectionMemoryEntity))
        await db.execute(delete(QueryCacheEntity))
        await db.execute(delete(RunSpanEntity))
        await db.execute(delete(ResearchRunEntity))
        await db.execute(delete(CollectionEntity))
        await db.execute(delete(WorkspaceEntity))
        await db.execute(delete(UserEntity).where(UserEntity.is_guest.is_(True)))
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

        # Recreate clean default workspace & collection (preserves users & user_sessions)
        ws_id = str(uuid.uuid4())
        workspace = WorkspaceEntity(
            id=ws_id,
            name="Default Research Workspace",
            description="Clean research environment",
            owner_id=None if settings.auth_mode == "local" else admin.id,
            is_demo_public=False,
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
async def get_ollama_status(admin: AuthUser = Depends(require_admin)):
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
async def get_provider_status(admin: AuthUser = Depends(require_admin)):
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

    if settings.app_mode == "openai_compatible":
        base_url = settings.openai_compat_base_url.rstrip("/")
        configured_model = settings.openai_compat_model.strip()
        if not base_url or not configured_model:
            return {
                "mode": "openai_compatible",
                "ready": False,
                "status": "missing_config",
                "model": configured_model or "unconfigured",
                "detail": "Set Base URL and Model Name in API Keys & Models",
            }
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if settings.openai_compat_api_key:
            headers["Authorization"] = f"Bearer {settings.openai_compat_api_key}"
        try:
            async with httpx.AsyncClient(
                timeout=4.0,
                trust_env=False,
                transport=PinnedOpenAICompatHTTPTransport(),
            ) as client:
                resp = await client.get(f"{base_url}/models", headers=headers)
            if resp.status_code in (401, 403):
                return {
                    "mode": "openai_compatible",
                    "ready": False,
                    "status": "invalid_key",
                    "model": configured_model,
                    "detail": f"Endpoint rejected API key (HTTP {resp.status_code})",
                }
            if resp.status_code in (404, 405):
                return {
                    "mode": "openai_compatible",
                    "ready": True,
                    "status": "ready",
                    "model": configured_model,
                    "detail": f"Endpoint reachable • {configured_model}",
                }
            if resp.status_code >= 400:
                return {
                    "mode": "openai_compatible",
                    "ready": False,
                    "status": "unreachable",
                    "model": configured_model,
                    "detail": f"Endpoint returned HTTP {resp.status_code}",
                }
            data = resp.json()
            raw_models = data.get("data") if isinstance(data, dict) else []
            available = [
                str(m.get("id")) for m in (raw_models or []) if isinstance(m, dict) and m.get("id")
            ]
            if available and configured_model not in available:
                return {
                    "mode": "openai_compatible",
                    "ready": False,
                    "status": "model_unavailable",
                    "model": configured_model,
                    "detail": f"Endpoint reachable, but '{configured_model}' is not listed",
                }
            return {
                "mode": "openai_compatible",
                "ready": True,
                "status": "ready",
                "model": configured_model,
                "detail": f"BYO endpoint ready • {configured_model}",
            }
        except Exception:
            return {
                "mode": "openai_compatible",
                "ready": False,
                "status": "unreachable",
                "model": configured_model,
                "detail": f"Could not reach {strip_url_userinfo(base_url)}",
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
async def pull_ollama_model(
    req: OllamaPullRequest,
    admin: AuthUser = Depends(require_admin),
):
    """Triggers downloading / pulling a local model into Ollama."""
    model_name = req.model_name.strip()
    if not re.fullmatch(r"[a-zA-Z0-9_.:\-/]+", model_name):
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






