"""In-memory events for Server-Sent Events. The stream never touches the database."""

import asyncio
import json


class Broker:
    def __init__(self) -> None:
        self.version = 0  # grows when the lists change; shows a page what it missed
        self._listeners: set[asyncio.Queue[str]] = set()

    def publish(self, name: str, **data: object) -> None:
        """Call from the event loop only."""
        if name in ("article", "list"):
            self.version += 1
        message = f"event: {name}\ndata: {json.dumps(data)}\n\n"
        for queue in list(self._listeners):
            if queue.full():
                queue.get_nowait()  # a stuck window loses old events, not memory
            queue.put_nowait(message)

    async def stream(self):
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=500)
        self._listeners.add(queue)
        try:
            yield f'event: hello\ndata: {{"version": {self.version}}}\n\n'
            while True:
                try:
                    yield await asyncio.wait_for(queue.get(), timeout=20)
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._listeners.discard(queue)
