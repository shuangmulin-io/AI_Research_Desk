import asyncio
import json
import time
from typing import Any, Dict, Tuple

TERMINAL_EVENTS = frozenset({"run_completed", "run_failed", "run_cancelled"})


class SSEManager:
    def __init__(self):
        self._queues: Dict[str, asyncio.Queue[Tuple[str, str]]] = {}
        self._created_at: Dict[str, float] = {}

    def cleanup_stale(self, max_age_seconds: float = 600.0) -> int:
        now = time.monotonic()
        stale_ids = [
            rid for rid, created in self._created_at.items()
            if (now - created) > max_age_seconds
        ]
        for rid in stale_ids:
            self.close_stream(rid)
        return len(stale_ids)

    def create_stream(self, run_id: str) -> asyncio.Queue[Tuple[str, str]]:
        self.cleanup_stale()
        q: asyncio.Queue[Tuple[str, str]] = asyncio.Queue()
        self._queues[run_id] = q
        self._created_at[run_id] = time.monotonic()
        return q

    def get_stream(self, run_id: str) -> asyncio.Queue[Tuple[str, str]]:
        if run_id not in self._queues:
            self.create_stream(run_id)
        return self._queues[run_id]

    async def emit(self, run_id: str, event_type: str, data: Dict[str, Any]):
        if run_id in self._queues:
            payload = json.dumps({"event": event_type, "data": data})
            await self._queues[run_id].put((event_type, f"data: {payload}\n\n"))

    def close_stream(self, run_id: str):
        self._queues.pop(run_id, None)
        self._created_at.pop(run_id, None)


sse_manager = SSEManager()
