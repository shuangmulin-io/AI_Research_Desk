import json
from typing import List, Dict, Any, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.entities import ChunkEntity, DocumentEntity
from app.models.schemas import EvidenceItem
from app.services.embeddings import EmbeddingService

try:
    from rank_bm25 import BM25Okapi
except ImportError:
    BM25Okapi = None

class HybridSearchService:
    @classmethod
    async def search(
        cls,
        session: AsyncSession,
        collection_id: str,
        query: str,
        top_k: int = 10,
        rrf_k: int = 60
    ) -> List[EvidenceItem]:
        """Backward-compatible single-query hybrid search."""
        return await cls.search_multi_queries(session, collection_id, [query], top_k=top_k, rrf_k=rrf_k)

    @classmethod
    async def search_multi_queries(
        cls,
        session: AsyncSession,
        collection_id: str,
        queries: List[str],
        top_k: int = 10,
        rrf_k: int = 60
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
            corpus_tokenized.append(chunk.text.lower().split())

        # Batch compute query embeddings
        query_vectors = EmbeddingService.get_embeddings_batch(clean_queries)

        # Build BM25 index once across the entire collection corpus
        bm25 = None
        if BM25Okapi and corpus_tokenized:
            bm25 = BM25Okapi(corpus_tokenized)

        # Score and aggregate RRF across all queries in memory
        combined_rrf: Dict[str, float] = {}
        for q_idx, query in enumerate(clean_queries):
            query_vector = query_vectors[q_idx] if q_idx < len(query_vectors) else []
            vector_scored = []
            for c in chunks_data:
                c_emb = c["embedding"]
                score = EmbeddingService.cosine_similarity(query_vector, c_emb) if (query_vector and c_emb) else 0.0
                vector_scored.append((c["chunk_id"], score))
            vector_ranked = sorted(vector_scored, key=lambda x: x[1], reverse=True)
            vector_rank_map = {cid: rank for rank, (cid, _) in enumerate(vector_ranked)}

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
                v_rank = vector_rank_map.get(cid, 999)
                b_rank = bm25_rank_map.get(cid, 999)
                score = (1.0 / (rrf_k + v_rank)) + (1.0 / (rrf_k + b_rank))
                # Maximize score across subquestions so the best matching passage surfaces
                combined_rrf[cid] = max(combined_rrf.get(cid, 0.0), score)

        sorted_by_rrf = sorted(chunks_data, key=lambda c: combined_rrf.get(c["chunk_id"], 0.0), reverse=True)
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
