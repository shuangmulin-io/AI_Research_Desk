import asyncio
import json
from typing import Dict, Any

class SSEManager:
    def __init__(self):
        self._queues: Dict[str, asyncio.Queue] = {}

    def create_stream(self, run_id: str) -> asyncio.Queue:
        q = asyncio.Queue()
        self._queues[run_id] = q
        return q

    def get_stream(self, run_id: str) -> asyncio.Queue:
        if run_id not in self._queues:
            self._queues[run_id] = asyncio.Queue()
        return self._queues[run_id]

    async def emit(self, run_id: str, event_type: str, data: Dict[str, Any]):
        if run_id in self._queues:
            payload = json.dumps({"event": event_type, "data": data})
            await self._queues[run_id].put(f"data: {payload}\n\n")

    def close_stream(self, run_id: str):
        if run_id in self._queues:
            del self._queues[run_id]

sse_manager = SSEManager()
