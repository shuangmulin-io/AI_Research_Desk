import asyncio
import json
import time
from typing import Any, Dict, Optional, Set, Tuple

TERMINAL_EVENTS = frozenset({"run_completed", "run_failed", "run_cancelled"})
MAX_QUEUE_SIZE = 512
MAX_QUEUES = 100


class SSEManager:
    def __init__(self):
        self._queues: Dict[str, asyncio.Queue[Tuple[str, str]]] = {}
        self._created_at: Dict[str, float] = {}

    def cleanup_stale(
        self,
        max_age_seconds: float = 600.0,
        active_run_ids: Optional[Set[str]] = None,
    ) -> int:
        now = time.monotonic()
        active = active_run_ids or set()
        stale_ids = [
            rid
            for rid, created in self._created_at.items()
            if rid not in active and (now - created) > max_age_seconds
        ]
        for rid in stale_ids:
            self.close_stream(rid)
        return len(stale_ids)

    def create_stream(
        self,
        run_id: str,
        active_run_ids: Optional[Set[str]] = None,
    ) -> asyncio.Queue[Tuple[str, str]]:
        active = active_run_ids or set()
        self.cleanup_stale(active_run_ids=active)
        if len(self._queues) >= MAX_QUEUES:
            evictable = sorted(
                (created, rid)
                for rid, created in self._created_at.items()
                if rid not in active
            )
            for _, rid in evictable:
                if len(self._queues) < MAX_QUEUES:
                    break
                self.close_stream(rid)
        q: asyncio.Queue[Tuple[str, str]] = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)
        self._queues[run_id] = q
        self._created_at[run_id] = time.monotonic()
        return q

    def get_stream(self, run_id: str) -> Optional[asyncio.Queue[Tuple[str, str]]]:
        return self._queues.get(run_id)

    async def emit(self, run_id: str, event_type: str, data: Dict[str, Any]):
        q = self._queues.get(run_id)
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

    def close_stream(self, run_id: str):
        self._queues.pop(run_id, None)
        self._created_at.pop(run_id, None)


sse_manager = SSEManager()
