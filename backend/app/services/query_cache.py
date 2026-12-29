import datetime
import hashlib
import json
import logging
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import CollectionEntity, QueryCacheEntity
from app.models.schemas import FinalReport, ResearchRunRequest

logger = logging.getLogger(__name__)

MAX_CACHE_ENTRIES_PER_COLLECTION = 100


class QueryCacheService:
    @staticmethod
    def normalize_question(question: str) -> str:
        return " ".join((question or "").strip().lower().split())

    @classmethod
    def compute_cache_key(
        cls,
        collection_id: str,
        collection_version: int,
        question: str,
        mode: str,
        execution_mode: str,
        model: str,
        compare_with_single_agent: bool,
    ) -> str:
        payload = {
            "collection_id": collection_id,
            "collection_version": int(collection_version),
            "question": cls.normalize_question(question),
            "mode": mode,
            "execution_mode": execution_mode,
            "model": model or "",
            "compare_with_single_agent": bool(compare_with_single_agent),
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def is_cacheable_request(req: ResearchRunRequest) -> bool:
        if req.bypass_cache:
            return False
        if req.enable_web_search:
            return False
        if req.follow_up_previous_run_id:
            return False
        if req.conversation_history:
            return False
        return True

    @staticmethod
    async def get_collection_version(db: AsyncSession, collection_id: str) -> int:
        res = await db.execute(
            select(CollectionEntity.version).where(CollectionEntity.id == collection_id)
        )
        ver = res.scalar_one_or_none()
        return int(ver) if ver is not None else 1

    @staticmethod
    async def bump_collection_version(db: AsyncSession, collection_id: str) -> int:
        """Atomically increments collection.version and purges stale cache rows for older versions."""
        upd_res = await db.execute(
            update(CollectionEntity)
            .where(CollectionEntity.id == collection_id)
            .values(version=func.coalesce(CollectionEntity.version, 1) + 1)
        )
        if (upd_res.rowcount or 0) == 0:
            return 1
        res = await db.execute(
            select(CollectionEntity.version).where(CollectionEntity.id == collection_id)
        )
        new_version = int(res.scalar_one_or_none() or 1)
        await db.execute(
            delete(QueryCacheEntity).where(
                QueryCacheEntity.collection_id == collection_id,
                QueryCacheEntity.collection_version < new_version,
            )
        )
        return new_version

    @staticmethod
    async def lookup(
        db: AsyncSession,
        collection_id: str,
        collection_version: int,
        cache_key: str,
    ) -> Optional[FinalReport]:
        res = await db.execute(
            select(QueryCacheEntity).where(
                QueryCacheEntity.collection_id == collection_id,
                QueryCacheEntity.collection_version == int(collection_version),
                QueryCacheEntity.cache_key == cache_key,
            )
        )
        entry = res.scalar_one_or_none()
        if entry is None:
            return None
        try:
            report = FinalReport.model_validate_json(entry.report_json)
        except Exception as exc:
            logger.warning("Corrupt query cache entry %s ignored: %s", entry.id, exc)
            return None

        entry.hit_count = int(entry.hit_count or 0) + 1
        entry.last_hit_at = datetime.datetime.now(datetime.timezone.utc)
        return report

    @staticmethod
    async def store(
        db: AsyncSession,
        collection_id: str,
        collection_version: int,
        cache_key: str,
        question: str,
        mode: str,
        model: str,
        report: FinalReport,
    ) -> None:
        res = await db.execute(
            select(QueryCacheEntity).where(
                QueryCacheEntity.collection_id == collection_id,
                QueryCacheEntity.cache_key == cache_key,
            )
        )
        existing = res.scalar_one_or_none()
        serialized = report.model_dump_json()
        if existing is not None:
            existing.collection_version = int(collection_version)
            existing.question = question
            existing.mode = mode
            existing.model = model or ""
            existing.report_json = serialized
            return

        db.add(
            QueryCacheEntity(
                id=f"qcache_{uuid.uuid4().hex[:16]}",
                collection_id=collection_id,
                collection_version=int(collection_version),
                cache_key=cache_key,
                question=question,
                mode=mode,
                model=model or "",
                report_json=serialized,
                hit_count=0,
            )
        )
        await db.flush()

        # Cap cache size per collection (prune oldest entries)
        rows = (
            await db.execute(
                select(QueryCacheEntity.id)
                .where(QueryCacheEntity.collection_id == collection_id)
                .order_by(QueryCacheEntity.created_at.desc())
            )
        ).scalars().all()
        if len(rows) > MAX_CACHE_ENTRIES_PER_COLLECTION:
            to_delete = rows[MAX_CACHE_ENTRIES_PER_COLLECTION:]
            await db.execute(
                delete(QueryCacheEntity).where(QueryCacheEntity.id.in_(to_delete))
            )

    @staticmethod
    async def get_stats(db: AsyncSession, collection_id: str) -> Dict[str, Any]:
        version = await QueryCacheService.get_collection_version(db, collection_id)
        count_res = await db.execute(
            select(
                func.count(QueryCacheEntity.id),
                func.coalesce(func.sum(QueryCacheEntity.hit_count), 0),
            ).where(QueryCacheEntity.collection_id == collection_id)
        )
        entries, total_hits = count_res.one()
        return {
            "collection_id": collection_id,
            "collection_version": version,
            "cached_entries": int(entries or 0),
            "total_hits": int(total_hits or 0),
        }

    @staticmethod
    async def clear(db: AsyncSession, collection_id: str) -> int:
        result = await db.execute(
            delete(QueryCacheEntity).where(QueryCacheEntity.collection_id == collection_id)
        )
        return int(result.rowcount or 0)
