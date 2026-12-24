"""Summary jobs, most urgent first. A running job is never interrupted."""

import asyncio
import heapq
import itertools
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import NamedTuple

import psutil

from app.llm.summarizer import LLMUnavailable

log = logging.getLogger(__name__)

USER = 0  # someone is waiting for it
NEW = 1  # short summaries of new items
STARRED = 3  # detailed text prepared in the background
MAX_PARALLEL = 4


class Job(NamedTuple):
    kind: str  # short, detailed
    article_id: int
    lang: str


def on_battery() -> bool:
    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError, RuntimeError):
        return False
    return battery is not None and battery.power_plugged is False


class SummaryQueue:
    def __init__(
        self,
        handler: Callable[[Job], Awaitable[None]],
        on_change: Callable[[], None],
        pause_background: Callable[[], bool] = lambda: False,
        parallel: Callable[[], int] = lambda: 1,
    ) -> None:
        self._handler = handler
        self._on_change = on_change
        self._pause_background = pause_background
        self._parallel = parallel
        self._heap: list[tuple[int, float, int, Job]] = []
        self._waiting: dict[Job, int] = {}  # job: priority
        self._ticket = itertools.count()
        self._wake = asyncio.Event()
        self._durations: deque[float] = deque(maxlen=10)
        self.active: set[Job] = set()
        self.problem: str | None = None  # why summaries stopped
        self.paused = False

    def submit(self, job: Job, priority: int, published: datetime) -> None:
        """Within a priority the newest item goes first. Asking again can only raise a job."""
        if job in self.active or self._waiting.get(job, 99) <= priority:
            return
        self._waiting[job] = priority
        age = -published.replace(tzinfo=UTC).timestamp()
        heapq.heappush(self._heap, (priority, age, next(self._ticket), job))
        self._wake.set()
        self._on_change()

    def cancel_background(self) -> None:
        self._waiting = {job: p for job, p in self._waiting.items() if p == USER}

    def clear(self) -> None:
        self._waiting.clear()
        self._heap.clear()

    def has(self, job: Job) -> bool:
        return job in self.active or job in self._waiting

    def remaining(self) -> int:
        shorts = sum(job.kind == "short" for job in self._waiting)
        return shorts + sum(job.kind == "short" for job in self.active)

    def average(self) -> float | None:
        return sum(self._durations) / len(self._durations) if self._durations else None

    def _next(self) -> Job | None:
        self.paused = False
        while self._heap:
            priority, _, _, job = self._heap[0]
            if self._waiting.get(job) != priority:  # cancelled, or raised to a higher priority
                heapq.heappop(self._heap)
                continue
            if priority != USER and self._pause_background():
                self.paused = True
                return None
            heapq.heappop(self._heap)
            del self._waiting[job]
            return job
        return None

    async def run(self) -> None:
        await asyncio.gather(*(self._work(number) for number in range(MAX_PARALLEL)))

    async def _work(self, number: int) -> None:
        while True:
            self._wake.clear()
            # A local model takes one job at a time; the other workers then stay idle.
            job = self._next() if number < self._parallel() else None
            if job is None:
                if number == 0:
                    self._on_change()
                try:
                    # When paused, look at the power supply again after a while.
                    await asyncio.wait_for(self._wake.wait(), 30 if self.paused else None)
                except TimeoutError:
                    pass
                continue
            self.active.add(job)
            self._on_change()
            started = time.monotonic()
            try:
                await self._handler(job)
                self.problem = None
                if job.kind == "short":
                    self._durations.append(time.monotonic() - started)
            except LLMUnavailable as exc:
                log.warning("Summaries stopped: %s", exc)
                self.problem = exc.code
                self.cancel_background()
            except Exception:
                log.exception("Summary job failed: %s %s", job.kind, job.article_id)
            finally:
                self.active.discard(job)
