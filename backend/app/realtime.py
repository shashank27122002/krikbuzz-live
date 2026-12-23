import asyncio, json
from collections import defaultdict
from fastapi import WebSocket

class MatchHub:
    def __init__(self):
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)
        self.lock = asyncio.Lock()
    async def connect(self, match_id: str, ws: WebSocket):
        await ws.accept()
        async with self.lock: self.connections[match_id].add(ws)
    async def disconnect(self, match_id: str, ws: WebSocket):
        async with self.lock: self.connections[match_id].discard(ws)
    async def publish(self, match_id: str, payload: dict):
        message = json.dumps(payload, default=str)
        async with self.lock: targets = list(self.connections[match_id])
        if not targets: return
        results = await asyncio.gather(*(ws.send_text(message) for ws in targets), return_exceptions=True)
        dead = [ws for ws, result in zip(targets, results) if isinstance(result, Exception)]
        if dead:
            async with self.lock:
                for ws in dead: self.connections[match_id].discard(ws)

hub = MatchHub()
