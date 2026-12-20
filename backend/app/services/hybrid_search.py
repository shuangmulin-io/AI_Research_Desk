import asyncio
import json
import logging
from typing import List, Dict, Any, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.entities import ChunkEntity, DocumentEntity
from app.models.schemas import EvidenceItem
from app.services.embeddings import EmbeddingService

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
        min_rerank_score: float = 0.15,
    ) -> List[EvidenceItem]:
        """Backward-compatible single-query hybrid search."""
        return await cls.search_multi_queries(
            session, collection_id, [query], top_k=top_k, rrf_k=rrf_k, min_rerank_score=min_rerank_score
        )

    @classmethod
    async def search_multi_queries(
        cls,
        session: AsyncSession,
        collection_id: str,
        queries: List[str],
        top_k: int = 10,
        rrf_k: int = 60,
        min_rerank_score: float = 0.15,
    ) -> List[EvidenceItem]:
        """High-performance multi-query hybrid search: loads DB and builds BM25 once, then batch embeds and scores."""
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
            meta = json.loads(chunk.metadata_json or "{}")
            chunks_data.append({
                "chunk_id": chunk.id,
                "doc_id": chunk.document_id,
                "filename": filename,
                "locator": chunk.locator,
                "text": chunk.text,
                "embedding": meta.get("embedding", [])
            })
            corpus_tokenized.append(f"{chunk.locator} {chunk.text}".lower().split())

        # Batch compute query embeddings asynchronously with RETRIEVAL_QUERY task_type
        query_vectors = await EmbeddingService.get_embeddings_batch_async(
            clean_queries, task_type="RETRIEVAL_QUERY"
        )

        # Build BM25 index once across the entire collection corpus
        bm25 = None
        if BM25Okapi and corpus_tokenized:
            bm25 = BM25Okapi(corpus_tokenized)

        # Score and aggregate RRF across all queries in memory
        combined_rrf: Dict[str, float] = {}
        warned_dim_mismatch = False
        for q_idx, query in enumerate(clean_queries):
            query_vector = query_vectors[q_idx] if q_idx < len(query_vectors) else []
            compatible_vector_scored = []
            for c in chunks_data:
                c_emb = c["embedding"]
                if query_vector and c_emb and len(query_vector) == len(c_emb):
                    score = EmbeddingService.cosine_similarity(query_vector, c_emb)
                    compatible_vector_scored.append((c["chunk_id"], score))

            vector_rank_map = {}
            if compatible_vector_scored:
                vector_ranked = sorted(compatible_vector_scored, key=lambda x: x[1], reverse=True)
                vector_rank_map = {cid: rank for rank, (cid, _) in enumerate(vector_ranked)}
            elif query_vector and any(c["embedding"] for c in chunks_data) and not warned_dim_mismatch:
                logger.warning(
                    "Embedding dimension mismatch between query and indexed chunks; falling back to BM25 ranking."
                )
                warned_dim_mismatch = True

            query_tokens = query.lower().split()
            bm25_rank_map = {}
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
                b_rank = bm25_rank_map.get(cid, 999)
                score = 1.0 / (rrf_k + b_rank)
                if cid in vector_rank_map:
                    score += 1.0 / (rrf_k + vector_rank_map[cid])
                # Maximize score across subquestions so the best matching passage surfaces
                combined_rrf[cid] = max(combined_rrf.get(cid, 0.0), score)

        sorted_by_rrf = sorted(chunks_data, key=lambda c: combined_rrf.get(c["chunk_id"], 0.0), reverse=True)
        candidate_limit = max(top_k * 2, 20)
        rrf_candidates = sorted_by_rrf[:candidate_limit]
        chunk_by_id = {c["chunk_id"]: c for c in rrf_candidates}

        ranker = await asyncio.to_thread(cls._get_reranker)
        if ranker is not None and RerankRequest is not None and rrf_candidates:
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

                evidence_items: List[EvidenceItem] = []
                for idx, (cid, score) in enumerate(filtered[:top_k]):
                    item = chunk_by_id[cid]
                    evidence_items.append(EvidenceItem(
                        evidence_id=f"ev_{idx+1:03d}",
                        source_id=item["doc_id"],
                        source_title=item["filename"],
                        source_url="",
                        locator=item["locator"],
                        passage=item["text"],
                        retrieval_method="hybrid+rerank",
                        retrieval_score=round(score, 4),
                        source_type="internal_upload",
                    ))
                return evidence_items
            except Exception as e:
                logger.warning("FlashRank reranking failed, falling back to RRF order: %s", e)

        top_candidates = sorted_by_rrf[:top_k]

        evidence_items: List[EvidenceItem] = []
        for idx, item in enumerate(top_candidates):
            evidence_items.append(EvidenceItem(
                evidence_id=f"ev_{idx+1:03d}",
                source_id=item["doc_id"],
                source_title=item["filename"],
                source_url="",
                locator=item["locator"],
                passage=item["text"],
                retrieval_method="hybrid",
                retrieval_score=round(combined_rrf.get(item["chunk_id"], 0.0), 4),
                source_type="internal_upload"
            ))

        return evidence_items
