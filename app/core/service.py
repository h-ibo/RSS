"""Ties the pipeline together: refresh, summary jobs, settings and events."""

import asyncio
import logging
import math
import platform
import shutil
import threading
import time
from pathlib import Path

import httpx
import psutil
from sqlmodel import select

from app.config import FRESH_WINDOW, MIN_RSS_CHARS, now
from app.core import verify
from app.core.events import Broker
from app.core.extractor import article_text
from app.core.fetcher import newest_first, refresh_all
from app.core.icons import update_icons
from app.core.queue import MAX_PARALLEL, NEW, STARRED, USER, Job, SummaryQueue, on_battery
from app.core.retention import clean
from app.core.version import newer_version
from app.db.models import Article, Summary
from app.db.settings import LIGHT_MODEL, STANDARD_MODEL, load_settings, save_settings
from app.db.writer import Database
from app.i18n import LANG, t
from app.llm.anthropic import AnthropicSummarizer
from app.llm.ollama import OllamaSummarizer
from app.llm.openai import GEMINI_URL, OPENAI_URL, OpenAISummarizer
from app.llm.providers import API_PROVIDERS
from app.llm.summarizer import LLMBadOutput, LLMUnavailable, Summarizer
from app.security.keys import KeyStore
from app.security.session import SessionGate
from app.security.transport import FetchError

log = logging.getLogger(__name__)

GB = 1024**3
MODEL_SIZES = {STANDARD_MODEL: 4.9, LIGHT_MODEL: 2.0}  # GB
MIN_TEXT = 80  # below this there is nothing to summarize
SLOW_SECONDS = 30


class Service:
    def __init__(
        self,
        db: Database,
        client: httpx.AsyncClient,
        llm_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.db = db
        self.client = client
        self.gate = SessionGate()
        self.keys = KeyStore()
        self.update: str | None = None  # a newer version of the app
        self._settings_lock = threading.RLock()
        self._icon_lock = asyncio.Lock()
        self.settings = load_settings(db)
        self.broker = Broker()
        self.queue = SummaryQueue(
            self._run_job,
            self.publish_progress,
            # Only a local model costs battery.
            lambda: self.local and self.settings.pause_on_battery and on_battery(),
            lambda: 1 if self.local else MAX_PARALLEL,
        )
        self.partial: dict[Job, str] = {}  # detailed text while it is being written
        self.refreshing: tuple[int, int] | None = None
        self.pull: dict | None = None
        self._llm_transport = llm_transport
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task] = set()

    # --- life cycle -------------------------------------------------------------------------

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.spawn(self.queue.run())
        self.spawn(asyncio.to_thread(self._clean))
        self.spawn(self._begin())

    async def _begin(self) -> None:
        if not self.local:
            await asyncio.to_thread(self.keys.load, self.settings.provider)
        if self.settings.onboarded:
            await self.refresh()
            self.update = await newer_version(self.client)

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

    @property
    def local(self) -> bool:
        return self.settings.provider == "ollama"

    def api_model(self, provider: str) -> str:
        return self.settings.api_models.get(provider) or API_PROVIDERS[provider].default_model

    def ollama(self) -> OllamaSummarizer:
        return OllamaSummarizer(self.settings.ollama_url, self.settings.model, self._llm_transport)

    def llm(self) -> Summarizer:
        """The chosen provider."""
        if self.local:
            return self.ollama()
        provider = self.settings.provider
        key = self.keys.cached(provider)
        if not key:
            raise LLMUnavailable("key_missing")
        model = self.api_model(provider)
        if provider == "anthropic":
            return AnthropicSummarizer(key, model)
        url = GEMINI_URL if provider == "gemini" else OPENAI_URL
        return OpenAISummarizer(key, model, url, self._llm_transport)

    def _count_tokens(self, tokens: int) -> None:
        if not tokens:
            return
        month = f"{now():%Y-%m}"
        with self._settings_lock:  # several jobs can finish together
            before = self.settings.tokens_used if self.settings.tokens_month == month else 0
            self.update_settings(tokens_month=month, tokens_used=before + tokens)

    # --- events -----------------------------------------------------------------------------

    def progress(self) -> dict:
        """The line in the top bar, and whether something is going on."""
        waiting = self.queue.remaining()
        parts = []
        if self.refreshing:
            done, total = self.refreshing
            parts.append(t("progress.sources", done=done, total=total))
        if waiting:
            parts.append(t("progress.waiting", n=waiting))
            if self.queue.paused:
                parts.append(t("progress.battery"))
            elif average := self.queue.average():
                minutes = math.ceil(average * waiting / 60)
                parts.append(t("progress.minutes", n=minutes))
        elif not self.refreshing and self.queue.problem:
            parts.append(t(f"error.{self.queue.problem}"))
        return {
            "text": " · ".join(parts),
            "busy": bool(self.refreshing),
            "updated": self.settings.last_refresh,
        }

    def publish_progress(self) -> None:
        self.broker.publish("progress", **self.progress())

    def changed(self, article_id: int) -> None:
        self.broker.publish("article", id=article_id)

    # --- refresh ----------------------------------------------------------------------------

    async def refresh(self) -> None:
        if self.refreshing is not None:
            return

        def step(done: int, total: int) -> None:
            self.refreshing = (done, total)
            self.publish_progress()

        self.refreshing = (0, 0)
        try:
            await refresh_all(self.client, self.db, step)
            await asyncio.to_thread(self.update_settings, last_refresh=now().isoformat() + "Z")
        finally:
            self.refreshing = None
        await self.enqueue()
        self.broker.publish("list")
        self.publish_progress()
        self.spawn(self.find_icons())

    async def find_icons(self) -> None:
        async with self._icon_lock:  # adding a source and a refresh can both ask for it
            await update_icons(
                self.client, self.db, lambda number: self.broker.publish("icon", id=number)
            )

    async def enqueue(self) -> None:
        """Queue every recent article without a summary, and detailed texts of starred ones."""

        def find():
            with self.db.read() as session:
                done = set(session.exec(select(Summary.article_id, Summary.kind)).all())
                fresh = [
                    (a.id, a.published_at)
                    for a in session.exec(newest_first(FRESH_WINDOW)).all()
                    if (a.id, "short") not in done
                ]
                starred = [
                    (a.id, a.published_at)
                    for a in session.exec(select(Article).where(Article.starred)).all()
                    if (a.id, "detailed") not in done
                ]
                return fresh, starred

        fresh, starred = await asyncio.to_thread(find)
        for article_id, published in fresh:
            self.queue.submit(Job("short", article_id), NEW, published)
        for article_id, published in starred:
            self.queue.submit(Job("detailed", article_id), STARRED, published)

    def request(self, kind: str, article: Article, priority: int = USER) -> Job:
        """Queue one job from a worker thread."""
        job = Job(kind, article.id)
        self.call(self.queue.submit, job, priority, article.published_at)
        return job

    # --- summary jobs -----------------------------------------------------------------------

    async def _text(self, article: Article, full: bool) -> str:
        """The text to summarize. The page is downloaded only when the feed text is too short."""
        rss = article.rss_text
        # In light mode the feed text is enough, unless it holds nothing (Hacker News).
        enough = MIN_TEXT if self.settings.light_mode else MIN_RSS_CHARS
        if not full and len(rss) >= enough:
            return rss
        if article.full_text:
            return article.full_text
        try:
            text, _ = await article_text(self.client, article.url)
        except FetchError as exc:
            log.info("No full text for article %s: %s", article.id, exc.code)
            text = ""
        useful = len(text) > len(rss)

        def save() -> None:
            with self.db.write() as session:
                if row := session.get(Article, article.id):
                    row.full_text = text if useful else None
                    row.preview_only = not useful

        await asyncio.to_thread(save)
        return text if useful else rss

    async def _run_job(self, job: Job) -> None:
        def load() -> tuple[Article | None, bool]:
            with self.db.read() as session:
                exists = session.exec(
                    select(Summary.id).where(
                        Summary.article_id == job.article_id,
                        Summary.kind == job.kind,
                        Summary.lang == LANG,
                    )
                ).first()
                return session.get(Article, job.article_id), exists is not None

        article, exists = await asyncio.to_thread(load)
        if article is None or exists:
            return
        error = None
        try:
            text = await self._text(article, full=job.kind == "detailed")
            if len(text) < MIN_TEXT:
                error = "no_text"
            elif job.kind == "short":
                await self._short(job, text)
            else:
                await self._detailed(job, text)
        except LLMBadOutput:
            error = "bad_output"
        finally:
            self.partial.pop(job, None)
            # Published after the job has left the queue, so that the page shows the result.
            asyncio.get_running_loop().call_soon(self.changed, job.article_id)
        if error:

            def save() -> None:
                with self.db.write() as session:
                    if row := session.get(Article, job.article_id):
                        row.summary_error = error

            await asyncio.to_thread(save)

    def _save_summary(self, summary: Summary, importance: int | None = None) -> None:
        with self.db.write() as session:
            row = session.get(Article, summary.article_id)
            if row is None:
                return
            row.summary_error = None
            if importance is not None:
                row.importance = importance
            session.add(summary)

    async def _short(self, job: Job, text: str) -> None:
        source = verify.split_sentences(text)
        llm = self.llm()
        try:
            result = await llm.short_summary(source)
        finally:
            await asyncio.to_thread(self._count_tokens, llm.tokens)
        sentences = []
        for sentence in result.summary:
            index, status = verify.locate(sentence.text, sentence.source, source)
            sentences.append(
                {
                    "text": sentence.text,
                    "status": status,
                    "quote": source[index - 1] if 1 <= index <= len(source) else "",
                }
            )
        summary = Summary(
            article_id=job.article_id,
            kind="short",
            lang=LANG,
            title=" ".join(result.title.split())[:300],
            text=" ".join(s.text for s in result.summary),
            sentences=sentences,
            model=llm.model,
        )
        await asyncio.to_thread(self._save_summary, summary, result.importance)

    async def _detailed(self, job: Job, text: str) -> None:
        llm = self.llm()
        written = ""
        last = 0.0
        try:
            async for part in llm.detailed(text):
                written += part
                self.partial[job] = written
                if time.monotonic() - last > 0.15:
                    last = time.monotonic()
                    self.broker.publish("detail", id=job.article_id, text=written)
        finally:
            await asyncio.to_thread(self._count_tokens, llm.tokens)
        if not written.strip():
            raise LLMBadOutput("detailed")
        summary = Summary(
            article_id=job.article_id, kind="detailed", lang=LANG, text=written, model=llm.model
        )
        await asyncio.to_thread(self._save_summary, summary)

    # --- model setup ------------------------------------------------------------------------

    @staticmethod
    def _suits_standard(memory: float) -> bool:
        apple = platform.system() == "Darwin" and platform.machine() == "arm64"
        return apple and memory > 8.5

    async def model_status(self) -> dict:
        try:
            names = await self.ollama().models()
        except LLMUnavailable:
            names = None
        memory = psutil.virtual_memory().total / GB
        wanted = self.settings.model
        installed = names is not None and (wanted in names or f"{wanted}:latest" in names)
        if installed:
            self.queue.problem = None
        return {
            "running": names is not None,
            "installed": installed,
            "names": names or [],
            "memory": round(memory),
            "low_memory": memory <= 8.5,
            "too_little_memory": memory <= 4.5,
            "sizes": MODEL_SIZES,
            "standard": STANDARD_MODEL,
            "light": LIGHT_MODEL,
            "suggested": "standard" if self._suits_standard(memory) else "light",
            "pull": self.pull,
        }

    def start_pull(self, model: str) -> str | None:
        """Start a download on the event loop. Returns an error code if it cannot start."""
        if self.pull and not self.pull["error"]:
            return "pull_running"
        free = shutil.disk_usage(Path.home()).free / GB
        if free < MODEL_SIZES[model] + 1:
            return "disk_space"
        self.pull = {"model": model, "done": 0, "total": 0, "error": None}
        self.spawn(self._pull(model))
        return None

    async def _pull(self, model: str) -> None:
        last = 0.0
        try:
            async for done, total in self.ollama().pull(model):
                self.pull |= {"done": done, "total": total}
                if time.monotonic() - last > 0.3:
                    last = time.monotonic()
                    self.broker.publish("pull", done=done, total=total)
            self.pull = None
            await asyncio.to_thread(self.update_settings, model=model)
            self.queue.problem = None
            if self.settings.onboarded:
                await self.enqueue()
        except LLMUnavailable as exc:
            log.warning("Model download failed: %s", exc)
            self.pull["error"] = "pull_failed"
        self.broker.publish("pull_end")

    async def speed_test(self) -> dict:
        """Summarize a sample and time it. The first run also loads the model."""
        source = verify.split_sentences(t("test.sample"))
        started = time.monotonic()
        try:
            llm = self.llm()
            result = await llm.short_summary(source)
        except LLMUnavailable as exc:
            return {"error": exc.code}
        except LLMBadOutput:
            return {"error": "bad_output"}
        seconds = time.monotonic() - started
        await asyncio.to_thread(self._count_tokens, llm.tokens)
        self.queue.problem = None
        return {
            "text": " ".join(s.text for s in result.summary),
            "seconds": max(1, round(seconds)),
            "slow": self.local and seconds > SLOW_SECONDS,
        }
