import asyncio
import json
import logging
from typing import List, Dict, Any, Literal, Optional
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.entities import ChunkEntity, DocumentEntity
from app.models.schemas import EvidenceItem
from app.services.embeddings import (
    EmbeddingService,
    cosine_similarities_batch,
    unpack_embedding_f32,
)

logger = logging.getLogger(__name__)

try:
    from rank_bm25 import BM25Okapi
except ImportError:
    BM25Okapi = None

try:
    from flashrank import Ranker, RerankRequest
except ImportError:
    Ranker = None
    RerankRequest = None


class HybridSearchService:
    _reranker: Any = None

    @classmethod
    def _get_reranker(cls) -> Any:
        if Ranker is None:
            return None
        if cls._reranker is None:
            try:
                cache_dir = settings.data_dir / "flashrank_cache"
                cache_dir.mkdir(parents=True, exist_ok=True)
                cls._reranker = Ranker(
                    model_name="ms-marco-TinyBERT-L-2-v2",
                    cache_dir=str(cache_dir),
                )
            except Exception as e:
                logger.warning("FlashRank reranker unavailable, falling back to RRF order: %s", e)
                cls._reranker = "unavailable"
        if cls._reranker == "unavailable":
            return None
        return cls._reranker

    @classmethod
    async def search(
        cls,
        session: AsyncSession,
        collection_id: str,
        query: str,
        top_k: int = 10,
        rrf_k: int = 60,
        min_rerank_score: float = 0.08,
        strategy: Literal["bm25", "vector", "hybrid", "hybrid_rerank"] = "hybrid_rerank",
    ) -> List[EvidenceItem]:
        """Backward-compatible single-query hybrid search."""
        return await cls.search_multi_queries(
            session,
            collection_id,
            [query],
            top_k=top_k,
            rrf_k=rrf_k,
            min_rerank_score=min_rerank_score,
            strategy=strategy,
        )

    @classmethod
    async def search_multi_queries(
        cls,
        session: AsyncSession,
        collection_id: str,
        queries: List[str],
        top_k: int = 10,
        rrf_k: int = 60,
        min_rerank_score: float = 0.08,
        strategy: Literal["bm25", "vector", "hybrid", "hybrid_rerank"] = "hybrid_rerank",
    ) -> List[EvidenceItem]:
        """High-performance multi-query hybrid search: loads DB and builds BM25 once, then batch embeds and scores."""
        if strategy not in ("bm25", "vector", "hybrid", "hybrid_rerank"):
            raise ValueError(f"Unsupported retrieval strategy: {strategy}")
        clean_queries = [q.strip() for q in queries if q and q.strip()]
        if not clean_queries:
            return []

        stmt = (
            select(ChunkEntity, DocumentEntity.filename)
            .join(DocumentEntity, ChunkEntity.document_id == DocumentEntity.id)
            .where(ChunkEntity.collection_id == collection_id)
        )
        res = await session.execute(stmt)
        rows = res.all()
        if not rows:
            return []

        chunks_data = []
        corpus_tokenized = []
        for chunk, filename in rows:
            try:
                meta = json.loads(chunk.metadata_json or "{}")
                if not isinstance(meta, dict):
                    meta = {}
            except Exception:
                meta = {}
            if chunk.embedding_blob:
                vec = unpack_embedding_f32(chunk.embedding_blob)
            else:
                raw_emb = meta.get("embedding") or []
                vec = (
                    np.asarray(raw_emb, dtype=np.float32)
                    if raw_emb
                    else np.empty((0,), dtype=np.float32)
                )
            chunks_data.append({
                "chunk_id": chunk.id,
                "doc_id": chunk.document_id,
                "filename": filename,
                "locator": chunk.locator,
                "text": chunk.text,
                "parent_id": meta.get("parent_id"),
                "parent_text": meta.get("parent_text"),
                "vec": vec,
            })
            corpus_tokenized.append(f"{chunk.locator} {chunk.text}".lower().split())

        use_vector = strategy in ("vector", "hybrid", "hybrid_rerank")
        use_bm25 = strategy in ("bm25", "hybrid", "hybrid_rerank")
        use_rerank = strategy == "hybrid_rerank"

        # Batch compute query embeddings asynchronously with RETRIEVAL_QUERY task_type
        query_vectors = (
            await EmbeddingService.get_embeddings_batch_async(
                clean_queries, task_type="RETRIEVAL_QUERY"
            )
            if use_vector
            else []
        )

        # Build BM25 index once across the entire collection corpus
        bm25 = None
        if use_bm25 and BM25Okapi and corpus_tokenized:
            bm25 = BM25Okapi(corpus_tokenized)

        # Score and aggregate across all queries in memory
        combined_score: Dict[str, float] = {}
        warned_dim_mismatch = False
        for q_idx, query in enumerate(clean_queries):
            vector_rank_map = {}
            vector_sim_map: Dict[str, float] = {}
            if use_vector:
                query_vector = query_vectors[q_idx] if q_idx < len(query_vectors) else []
                compatible_ids: List[str] = []
                compatible_vecs: List[np.ndarray] = []
                q_len = len(query_vector)
                if q_len > 0:
                    for c in chunks_data:
                        vec = c["vec"]
                        if vec.size == q_len:
                            compatible_ids.append(c["chunk_id"])
                            compatible_vecs.append(vec)

                if compatible_vecs:
                    matrix = np.vstack(compatible_vecs).astype(np.float32, copy=False)
                    scores = cosine_similarities_batch(query_vector, matrix)
                    compatible_vector_scored = [
                        (cid, float(score)) for cid, score in zip(compatible_ids, scores)
                    ]
                    for cid, score in compatible_vector_scored:
                        vector_sim_map[cid] = score
                    vector_ranked = sorted(compatible_vector_scored, key=lambda x: x[1], reverse=True)
                    vector_rank_map = {cid: rank for rank, (cid, _) in enumerate(vector_ranked)}
                elif query_vector and any(c["vec"].size > 0 for c in chunks_data) and not warned_dim_mismatch:
                    logger.warning(
                        "Embedding dimension mismatch between query and indexed chunks; falling back to BM25 ranking."
                    )
                    warned_dim_mismatch = True

            bm25_rank_map = {}
            if use_bm25:
                query_tokens = query.lower().split()
                if bm25 and corpus_tokenized:
                    bm25_scores = bm25.get_scores(query_tokens)
                    bm25_scored = [(chunks_data[i]["chunk_id"], float(bm25_scores[i])) for i in range(len(chunks_data))]
                    bm25_ranked = sorted(bm25_scored, key=lambda x: x[1], reverse=True)
                    bm25_rank_map = {cid: rank for rank, (cid, _) in enumerate(bm25_ranked)}
                else:
                    overlap_scores = []
                    for i, tokens in enumerate(corpus_tokenized):
                        overlap = sum(1 for q in query_tokens if q in tokens)
                        overlap_scores.append((chunks_data[i]["chunk_id"], overlap))
                    overlap_ranked = sorted(overlap_scores, key=lambda x: x[1], reverse=True)
                    bm25_rank_map = {cid: rank for rank, (cid, _) in enumerate(overlap_ranked)}

            for c in chunks_data:
                cid = c["chunk_id"]
                if strategy == "vector":
                    score = vector_sim_map.get(cid, -1.0)
                elif strategy == "bm25":
                    score = 1.0 / (rrf_k + bm25_rank_map.get(cid, 999))
                else:
                    b_rank = bm25_rank_map.get(cid, 999)
                    score = 1.0 / (rrf_k + b_rank)
                    if cid in vector_rank_map:
                        score += 1.0 / (rrf_k + vector_rank_map[cid])
                # Maximize score across subquestions so the best matching passage surfaces
                if cid not in combined_score or score > combined_score[cid]:
                    combined_score[cid] = score

        sorted_by_score = sorted(chunks_data, key=lambda c: combined_score.get(c["chunk_id"], -1.0), reverse=True)
        candidate_limit = max(top_k * 3, 24)
        rrf_candidates = sorted_by_score[:candidate_limit]
        chunk_by_id = {c["chunk_id"]: c for c in rrf_candidates}

        def _build_expanded_evidence(
            ordered: List[tuple], method_label: str
        ) -> List[EvidenceItem]:
            items: List[EvidenceItem] = []
            seen_parents = set()
            for item, score in ordered:
                parent_id = item.get("parent_id")
                parent_text = item.get("parent_text")
                dedup_key = (item["doc_id"], parent_id) if parent_id else None
                if dedup_key is not None:
                    if dedup_key in seen_parents:
                        continue
                    seen_parents.add(dedup_key)
                passage = (
                    parent_text
                    if parent_text and len(parent_text) > len(item["text"])
                    else item["text"]
                )
                items.append(
                    EvidenceItem(
                        evidence_id=f"ev_{len(items) + 1:03d}",
                        source_id=item["doc_id"],
                        source_title=item["filename"],
                        source_url="",
                        locator=item["locator"],
                        passage=passage,
                        retrieval_method=method_label,
                        retrieval_score=round(score, 4),
                        source_type="internal_upload",
                    )
                )
                if len(items) >= top_k:
                    break
            return items

        ranker = await asyncio.to_thread(cls._get_reranker) if use_rerank else None
        if use_rerank and ranker is not None and RerankRequest is not None and rrf_candidates:
            try:
                passages = [
                    {"id": c["chunk_id"], "text": f"{c['locator']}\n{c['text']}"}
                    for c in rrf_candidates
                ]
                unique_queries = list(dict.fromkeys(clean_queries))[:8]

                def _rerank_per_query() -> Dict[str, float]:
                    best_scores: Dict[str, float] = {}
                    for q in unique_queries:
                        reranked = ranker.rerank(RerankRequest(query=q, passages=passages))
                        for r in reranked:
                            cid = r.get("id")
                            if cid in chunk_by_id:
                                score = float(r.get("score", 0.0))
                                if score > best_scores.get(cid, -1.0):
                                    best_scores[cid] = score
                    return best_scores

                best_scores = await asyncio.to_thread(_rerank_per_query)
                filtered = [
                    (cid, score)
                    for cid, score in best_scores.items()
                    if score >= min_rerank_score
                ]
                filtered.sort(key=lambda item: item[1], reverse=True)
                ordered_reranked = [(chunk_by_id[cid], score) for cid, score in filtered]
                return _build_expanded_evidence(ordered_reranked, "hybrid+rerank")
            except Exception as e:
                logger.warning("FlashRank reranking failed, falling back to RRF order: %s", e)

        fallback_method = strategy if strategy in ("bm25", "vector") else "hybrid"
        ordered_fallback = [
            (item, combined_score.get(item["chunk_id"], 0.0))
            for item in sorted_by_score[:candidate_limit]
        ]
        return _build_expanded_evidence(ordered_fallback, fallback_method)

    @classmethod
    async def fetch_collection_overview(
        cls,
        session: AsyncSession,
        collection_id: str,
        top_k: int = 12,
    ) -> List[EvidenceItem]:
        """Returns round-robin representative passages across all documents in a collection for broad queries."""
        stmt = (
            select(ChunkEntity, DocumentEntity.filename)
            .join(DocumentEntity, ChunkEntity.document_id == DocumentEntity.id)
            .where(
                ChunkEntity.collection_id == collection_id,
                ChunkEntity.chunk_index < top_k,
            )
            .order_by(DocumentEntity.created_at.asc(), ChunkEntity.chunk_index.asc())
            .limit(max(top_k * 20, 100))
        )
        rows = (await session.execute(stmt)).all()
        if not rows:
            return []

        by_doc: Dict[str, List[Dict[str, Any]]] = {}
        doc_order: List[str] = []
        for chunk, filename in rows:
            try:
                meta = json.loads(chunk.metadata_json or "{}")
                if not isinstance(meta, dict):
                    meta = {}
            except Exception:
                meta = {}
            doc_id = chunk.document_id
            if doc_id not in by_doc:
                by_doc[doc_id] = []
                doc_order.append(doc_id)
            by_doc[doc_id].append({
                "doc_id": doc_id,
                "filename": filename,
                "locator": chunk.locator,
                "text": chunk.text,
                "parent_id": meta.get("parent_id"),
                "parent_text": meta.get("parent_text"),
            })

        items: List[EvidenceItem] = []
        seen_parents = set()
        round_idx = 0
        while len(items) < top_k:
            added_this_round = False
            for doc_id in doc_order:
                doc_chunks = by_doc[doc_id]
                if round_idx >= len(doc_chunks):
                    continue
                item = doc_chunks[round_idx]
                parent_id = item.get("parent_id")
                parent_text = item.get("parent_text")
                dedup_key = (item["doc_id"], parent_id) if parent_id else None
                if dedup_key is not None:
                    if dedup_key in seen_parents:
                        continue
                    seen_parents.add(dedup_key)
                passage = (
                    parent_text
                    if parent_text and len(parent_text) > len(item["text"])
                    else item["text"]
                )
                items.append(
                    EvidenceItem(
                        evidence_id=f"ev_{len(items) + 1:03d}",
                        source_id=item["doc_id"],
                        source_title=item["filename"],
                        source_url="",
                        locator=item["locator"],
                        passage=passage,
                        retrieval_method="collection_overview",
                        retrieval_score=1.0,
                        source_type="internal_upload",
                    )
                )
                added_this_round = True
                if len(items) >= top_k:
                    break
            if not added_this_round:
                break
            round_idx += 1

        return items
