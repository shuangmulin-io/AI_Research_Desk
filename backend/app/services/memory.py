import datetime
import hashlib
import json
import re
import uuid
from typing import Any, Dict, List, Set

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import CollectionMemoryEntity, MemoryEdgeEntity
from app.models.schemas import FinalReport
from app.services.graph_memory import GraphMemoryService

MIN_MEMORY_CONFIDENCE = 0.75
MAX_MEMORIES_PER_COLLECTION = 200

_STOP_WORDS = frozenset({
    "the", "and", "for", "with", "what", "are", "that", "from", "this",
    "does", "how", "when", "where", "which", "who", "into", "about",
    "your", "our", "their", "has", "have", "had", "was", "were", "will",
    "can", "could", "should", "would", "not", "but", "all", "any",
})


def normalize_fact_hash(text: str) -> str:
    """Computes a stable SHA-256 hash over normalized fact text for deduplication."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip().lower()).rstrip(".,;:")
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def _tokenize(text: str) -> Set[str]:
    tokens = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {t for t in tokens if t not in _STOP_WORDS}


def _safe_json_list(raw: str) -> List[str]:
    try:
        parsed = json.loads(raw or "[]")
        if isinstance(parsed, list):
            return [str(x) for x in parsed if x]
    except Exception:
        pass
    return []


class MemoryService:
    """Collection-scoped persistent verified fact store with provenance-bound invalidation."""

    @staticmethod
    def entity_to_dict(row: CollectionMemoryEntity) -> Dict[str, Any]:
        return {
            "id": row.id,
            "collection_id": row.collection_id,
            "source_run_id": row.source_run_id,
            "fact_text": row.fact_text,
            "claim_type": row.claim_type or "source_fact",
            "confidence": float(row.confidence or 0.0),
            "verification_notes": row.verification_notes or "",
            "source_document_ids": _safe_json_list(row.source_document_ids_json),
            "source_locators": _safe_json_list(row.source_locators_json),
            "hit_count": int(row.hit_count or 1),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @classmethod
    async def save_verified_claims_from_report(
        cls,
        session: AsyncSession,
        collection_id: str,
        report: FinalReport,
    ) -> int:
        """Persists strictly supported, high-confidence, internal-doc-backed claims."""
        ev_by_id = {e.evidence_id: e for e in (report.evidence_packets or [])}
        now = datetime.datetime.now(datetime.timezone.utc)
        saved_count = 0

        for claim in report.claims or []:
            fact_text = (claim.text or "").strip()
            if not fact_text:
                continue
            if claim.support_status != "supported":
                continue
            if float(claim.confidence or 0.0) < MIN_MEMORY_CONFIDENCE:
                continue

            internal_doc_ids: List[str] = []
            locators: List[str] = []
            seen_docs = set()
            seen_locs = set()
            for eid in claim.evidence_ids or []:
                ev = ev_by_id.get(eid)
                if ev is None or ev.source_type != "internal_upload" or not ev.source_id:
                    continue
                if ev.source_id not in seen_docs:
                    seen_docs.add(ev.source_id)
                    internal_doc_ids.append(ev.source_id)
                loc_str = f"{ev.source_title} ({ev.locator})" if ev.locator else ev.source_title
                if loc_str and loc_str not in seen_locs:
                    seen_locs.add(loc_str)
                    locators.append(loc_str)

            # Never persist web-only or ungrounded claims into durable collection memory
            if not internal_doc_ids:
                continue

            fhash = normalize_fact_hash(fact_text)
            res = await session.execute(
                select(CollectionMemoryEntity).where(
                    CollectionMemoryEntity.collection_id == collection_id,
                    CollectionMemoryEntity.fact_hash == fhash,
                )
            )
            existing = res.scalar_one_or_none()
            if existing is not None:
                merged_docs = list(dict.fromkeys(_safe_json_list(existing.source_document_ids_json) + internal_doc_ids))
                merged_locs = list(dict.fromkeys(_safe_json_list(existing.source_locators_json) + locators))
                existing.source_document_ids_json = json.dumps(merged_docs)
                existing.source_locators_json = json.dumps(merged_locs)
                existing.confidence = max(float(existing.confidence or 0.0), float(claim.confidence or 0.0))
                existing.hit_count = int(existing.hit_count or 1) + 1
                existing.source_run_id = report.run_id
                existing.updated_at = now
                if claim.verification_notes:
                    existing.verification_notes = claim.verification_notes
                mem_id = existing.id
                edge_docs = merged_docs
                edge_conf = float(existing.confidence or 0.0)
            else:
                mem_id = f"mem_{uuid.uuid4().hex[:12]}"
                session.add(
                    CollectionMemoryEntity(
                        id=mem_id,
                        collection_id=collection_id,
                        source_run_id=report.run_id,
                        fact_text=fact_text,
                        fact_hash=fhash,
                        claim_type=claim.claim_type or "source_fact",
                        confidence=float(claim.confidence or 0.0),
                        verification_notes=claim.verification_notes or "",
                        source_document_ids_json=json.dumps(internal_doc_ids),
                        source_locators_json=json.dumps(locators),
                        hit_count=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                edge_docs = internal_doc_ids
                edge_conf = float(claim.confidence or 0.0)
            await session.flush()
            await GraphMemoryService.store_edges_for_memory(
                session, collection_id, mem_id, edge_docs, fact_text, edge_conf
            )
            saved_count += 1

        if saved_count > 0:
            await session.flush()
            all_rows = (
                await session.execute(
                    select(CollectionMemoryEntity)
                    .where(CollectionMemoryEntity.collection_id == collection_id)
                    .order_by(
                        CollectionMemoryEntity.hit_count.asc(),
                        CollectionMemoryEntity.confidence.asc(),
                        CollectionMemoryEntity.updated_at.asc(),
                    )
                )
            ).scalars().all()
            excess = len(all_rows) - MAX_MEMORIES_PER_COLLECTION
            if excess > 0:
                for row in all_rows[:excess]:
                    await session.delete(row)

        return saved_count

    @classmethod
    async def retrieve_relevant_memories(
        cls,
        session: AsyncSession,
        collection_id: str,
        question: str,
        limit: int = 6,
    ) -> List[Dict[str, Any]]:
        """Returns up to `limit` relevant prior verified facts scored by keyword overlap."""
        rows = (
            await session.execute(
                select(CollectionMemoryEntity).where(
                    CollectionMemoryEntity.collection_id == collection_id
                )
            )
        ).scalars().all()
        if not rows:
            return []

        q_tokens = _tokenize(question)
        scored = []
        for row in rows:
            f_tokens = _tokenize(row.fact_text)
            if q_tokens:
                overlap = len(q_tokens & f_tokens) / max(1, len(q_tokens))
                if overlap <= 0.0:
                    continue
            else:
                overlap = 0.0
            score = (
                (overlap * 2.0)
                + (float(row.confidence or 0.0) * 0.35)
                + min(0.3, (int(row.hit_count or 1) - 1) * 0.05)
            )
            scored.append((score, int(row.hit_count or 1), float(row.confidence or 0.0), row))

        scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        return [cls.entity_to_dict(item[3]) for item in scored[: max(1, limit)]]

    @classmethod
    async def list_memories(
        cls,
        session: AsyncSession,
        collection_id: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        rows = (
            await session.execute(
                select(CollectionMemoryEntity)
                .where(CollectionMemoryEntity.collection_id == collection_id)
                .order_by(
                    CollectionMemoryEntity.hit_count.desc(),
                    CollectionMemoryEntity.confidence.desc(),
                    CollectionMemoryEntity.updated_at.desc(),
                )
                .limit(max(1, min(500, limit)))
            )
        ).scalars().all()
        return [cls.entity_to_dict(r) for r in rows]

    @classmethod
    async def invalidate_for_document(
        cls,
        session: AsyncSession,
        collection_id: str,
        document_id: str,
    ) -> int:
        """Deletes every memory entry and graph edge referencing `document_id` inside `collection_id`."""
        await GraphMemoryService.invalidate_for_document(session, collection_id, document_id)
        rows = (
            await session.execute(
                select(CollectionMemoryEntity).where(
                    CollectionMemoryEntity.collection_id == collection_id
                )
            )
        ).scalars().all()
        removed = 0
        for row in rows:
            doc_ids = _safe_json_list(row.source_document_ids_json)
            if document_id in doc_ids:
                await session.execute(
                    delete(MemoryEdgeEntity).where(MemoryEdgeEntity.memory_id == row.id)
                )
                await session.delete(row)
                removed += 1
        return removed

    @classmethod
    async def delete_memory(
        cls,
        session: AsyncSession,
        collection_id: str,
        memory_id: str,
    ) -> bool:
        res = await session.execute(
            select(CollectionMemoryEntity).where(
                CollectionMemoryEntity.id == memory_id,
                CollectionMemoryEntity.collection_id == collection_id,
            )
        )
        row = res.scalar_one_or_none()
        if row is None:
            return False
        await session.execute(
            delete(MemoryEdgeEntity).where(MemoryEdgeEntity.memory_id == memory_id)
        )
        await session.delete(row)
        return True

    @classmethod
    async def clear_collection_memories(
        cls,
        session: AsyncSession,
        collection_id: str,
    ) -> int:
        await GraphMemoryService.clear_collection_graph(session, collection_id)
        res = await session.execute(
            delete(CollectionMemoryEntity).where(
                CollectionMemoryEntity.collection_id == collection_id
            )
        )
        return int(res.rowcount or 0)
