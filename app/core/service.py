"""Ties the parts together: refresh, settings and events."""

import asyncio
import logging
import threading
from datetime import datetime

import httpx

from app.config import REFRESH_EVERY, now
from app.core.events import Broker
from app.core.fetcher import refresh_all
from app.core.icons import update_icons
from app.core.retention import clean
from app.core.updater import Updater
from app.db.settings import load_settings, save_settings
from app.db.writer import Database
from app.i18n import t
from app.security.session import SessionGate

log = logging.getLogger(__name__)


class Service:
    def __init__(self, db: Database, client: httpx.AsyncClient) -> None:
        self.db = db
        self.client = client
        self.gate = SessionGate()
        self._settings_lock = threading.RLock()
        self._icon_lock = asyncio.Lock()
        self.settings = load_settings(db)
        self.broker = Broker()
        self.updater = Updater(client, self.broker, db.path.parent / "update")
        self.refreshing: tuple[int, int] | None = None
        self._refreshed_on = self._today()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task] = set()

    # --- life cycle -------------------------------------------------------------------------

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.spawn(asyncio.to_thread(self._clean))
        self.spawn(self._keep_fresh())
        if self.settings.onboarded:
            self.spawn(self.updater.watch())

    async def _keep_fresh(self) -> None:
        """A busy feed drops its older headlines within hours, so one look a day is not enough."""
        while True:
            if self.settings.onboarded:
                try:
                    await self.refresh()
                except Exception:
                    log.exception("Refresh failed")
            await asyncio.sleep(REFRESH_EVERY)

    async def stop(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.client.aclose()

    def spawn(self, work) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception():
            log.error("Background work failed", exc_info=task.exception())

    def call(self, function, *args) -> None:
        """Run something on the event loop from a worker thread."""
        self._loop.call_soon_threadsafe(function, *args)

    def _clean(self) -> None:
        with self.db.write() as session:
            clean(session, self.settings.keep_days)

    def update_settings(self, **values: object) -> None:
        with self._settings_lock:
            save_settings(self.db, **values)
            self.settings = load_settings(self.db)

    # --- events -----------------------------------------------------------------------------

    def progress(self) -> dict:
        """The line in the top bar, and whether something is going on."""
        text = ""
        if self.refreshing:
            done, total = self.refreshing
            text = t("progress.sources", done=done, total=total)
        return {
            "text": text,
            "busy": bool(self.refreshing),
            "updated": self.settings.last_refresh,
        }

    def publish_progress(self) -> None:
        self.broker.publish("progress", **self.progress())

    def changed(self, article_id: int) -> None:
        self.broker.publish("article", id=article_id)

    def list_changed(self) -> None:
        self.broker.publish("list")

    # --- refresh ----------------------------------------------------------------------------

    @staticmethod
    def _today():
        return datetime.now().astimezone().date()

    async def refresh(self) -> None:
        if self.refreshing is not None:
            return

        def step(done: int, total: int) -> None:
            self.refreshing = (done, total)
            self.publish_progress()

        self.refreshing = (0, 0)
        try:
            added = await refresh_all(self.client, self.db, step)
            await asyncio.to_thread(self.update_settings, last_refresh=now().isoformat() + "Z")
        finally:
            self.refreshing = None
        day = self._today()
        if added or day != self._refreshed_on:  # after midnight yesterday's list has to go
            self.list_changed()
        self._refreshed_on = day
        self.publish_progress()
        self.spawn(self.find_icons())

    async def find_icons(self) -> None:
        async with self._icon_lock:  # adding a source and a refresh can both ask for it
            await update_icons(
                self.client, self.db, lambda number: self.broker.publish("icon", id=number)
            )
