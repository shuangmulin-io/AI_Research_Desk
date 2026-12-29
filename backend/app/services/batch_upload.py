import asyncio
import json
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

BATCH_TERMINAL_EVENTS = frozenset({"batch_completed"})
MAX_BATCH_FILES = 20
MAX_CONCURRENT_BATCHES = 3
MAX_QUEUE_SIZE = 512
MAX_RETAINED_BATCHES = 50


class BatchUploadManager:
    def __init__(self):
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._queues: Dict[str, asyncio.Queue[Tuple[str, str]]] = {}
        self._created_at: Dict[str, float] = {}
        self._reserved_slots: int = 0

    def active_batch_count(self) -> int:
        return sum(1 for j in self._jobs.values() if j.get("status") == "running")

    def active_batch_count_for_user(self, user_id: str) -> int:
        return sum(
            1
            for j in self._jobs.values()
            if j.get("status") == "running" and j.get("owner_user_id") == user_id
        )

    def try_reserve_slot(self) -> bool:
        if self.active_batch_count() + self._reserved_slots >= MAX_CONCURRENT_BATCHES:
            return False
        self._reserved_slots += 1
        return True

    def release_slot(self) -> None:
        if self._reserved_slots > 0:
            self._reserved_slots -= 1

    def cleanup_stale(self, max_age_seconds: float = 600.0) -> int:
        now = time.monotonic()
        stale_ids = [
            bid
            for bid, created in list(self._created_at.items())
            if self._jobs.get(bid, {}).get("status") != "running"
            and (now - created) > max_age_seconds
        ]
        for bid in stale_ids:
            self._jobs.pop(bid, None)
            self._queues.pop(bid, None)
            self._created_at.pop(bid, None)

        # Hard cap on retained finished jobs
        if len(self._jobs) > MAX_RETAINED_BATCHES:
            finished = [
                (self._created_at.get(bid, 0.0), bid)
                for bid, job in self._jobs.items()
                if job.get("status") != "running"
            ]
            finished.sort()
            excess = len(self._jobs) - MAX_RETAINED_BATCHES
            for _, bid in finished[:excess]:
                self._jobs.pop(bid, None)
                self._queues.pop(bid, None)
                self._created_at.pop(bid, None)
        return len(stale_ids)

    def create_batch(
        self,
        collection_id: str,
        filenames: List[str],
        *,
        from_reservation: bool = False,
        owner_user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if from_reservation and self._reserved_slots > 0:
            self._reserved_slots -= 1
        self.cleanup_stale()
        batch_id = f"batch_{uuid.uuid4().hex[:12]}"
        files = [
            {
                "index": idx,
                "filename": name,
                "status": "queued",
                "document_id": None,
                "chunk_count": 0,
                "word_count": 0,
                "error": None,
            }
            for idx, name in enumerate(filenames)
        ]
        job: Dict[str, Any] = {
            "batch_id": batch_id,
            "collection_id": collection_id,
            "owner_user_id": owner_user_id,
            "status": "running",
            "total_files": len(files),
            "completed_files": 0,
            "succeeded": 0,
            "duplicates": 0,
            "failed": 0,
            "collection_version": None,
            "files": files,
        }
        self._jobs[batch_id] = job
        self._queues[batch_id] = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)
        self._created_at[batch_id] = time.monotonic()
        return job

    def get_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        job = self._jobs.get(batch_id)
        if job is None:
            return None
        return {**job, "files": [dict(f) for f in job["files"]]}

    def get_stream(self, batch_id: str) -> Optional[asyncio.Queue[Tuple[str, str]]]:
        return self._queues.get(batch_id)

    def _recompute_counts(self, job: Dict[str, Any]) -> None:
        succeeded = 0
        duplicates = 0
        failed = 0
        for f in job["files"]:
            st = f["status"]
            if st == "completed":
                succeeded += 1
            elif st == "duplicate":
                duplicates += 1
            elif st == "failed":
                failed += 1
        job["succeeded"] = succeeded
        job["duplicates"] = duplicates
        job["failed"] = failed
        job["completed_files"] = succeeded + duplicates + failed

    def mark_file(
        self,
        batch_id: str,
        index: int,
        status: str,
        *,
        document_id: Optional[str] = None,
        chunk_count: int = 0,
        word_count: int = 0,
        error: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        job = self._jobs.get(batch_id)
        if job is None or not (0 <= index < len(job["files"])):
            return None
        entry = job["files"][index]
        entry["status"] = status
        if document_id is not None:
            entry["document_id"] = document_id
        if chunk_count:
            entry["chunk_count"] = chunk_count
        if word_count:
            entry["word_count"] = word_count
        if error is not None:
            entry["error"] = error
        self._recompute_counts(job)
        return dict(entry)

    async def emit(self, batch_id: str, event_type: str, data: Dict[str, Any]) -> None:
        job = self._jobs.get(batch_id)
        if job is not None and event_type == "batch_completed":
            job["status"] = "completed"
            if data.get("collection_version") is not None:
                job["collection_version"] = data["collection_version"]
            self._recompute_counts(job)
            data = {**job, "files": [dict(f) for f in job["files"]]}

        q = self._queues.get(batch_id)
        if q is None:
            return
        payload = json.dumps({"event": event_type, "data": data})
        item = (event_type, f"data: {payload}\n\n")
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def close_stream(self, batch_id: str) -> None:
        self._queues.pop(batch_id, None)


batch_upload_manager = BatchUploadManager()
