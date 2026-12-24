import json
import re
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from keyring.errors import PasswordDeleteError

from app.core.service import Service
from app.db.writer import Database
from app.security.transport import safe_client

FIXTURES = Path(__file__).parent / "fixtures"


def rss(*items: dict, title: str = "Test Feed") -> bytes:
    """A feed. Item keys: title, link, guid, description, hours (age; None leaves out the date)."""
    out = []
    for item in items:
        parts = [f"<title>{item['title']}</title>", f"<link>{item['link']}</link>"]
        if guid := item.get("guid"):
            parts.append(f"<guid isPermaLink='false'>{guid}</guid>")
        parts.append(f"<description><![CDATA[{item.get('description', '')}]]></description>")
        if item.get("hours", 1) is not None:
            date = datetime.now(UTC) - timedelta(hours=item.get("hours", 1))
            parts.append(f"<pubDate>{format_datetime(date)}</pubDate>")
        if comments := item.get("comments"):
            parts.append(f"<comments>{comments}</comments>")
        out.append(f"<item>{''.join(parts)}</item>")
    return (
        f"<?xml version='1.0' encoding='utf-8'?><rss version='2.0'><channel><title>{title}</title>"
        f"<link>https://example.com/</link>{''.join(out)}</channel></rss>"
    ).encode()


class FakeWeb:
    """Answers for the outside world. pages[url] is bytes, a Response or a function."""

    def __init__(self) -> None:
        self.pages: dict = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        page = self.pages.get(str(request.url))
        if page is None:
            return httpx.Response(404)
        if callable(page):
            return page(request)
        if isinstance(page, httpx.Response):
            return page
        kind = "text/html" if page.lstrip()[:5].lower() in (b"<html", b"<!doc") else "text/xml"
        return httpx.Response(200, content=page, headers={"content-type": kind})


class FakeOllama:
    """Speaks the parts of the Ollama API the app uses."""

    def __init__(self) -> None:
        self.running = True
        self.models = ["llama3.1:8b"]
        self.chats: list[dict] = []
        self.answers: list[str] = []  # used first; then a summary made from the text

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not self.running:
            raise httpx.ConnectError("refused")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in self.models]})
        body = json.loads(request.content)
        if request.url.path == "/api/pull":
            self.models.append(body["model"])
            lines = [
                {"status": "pulling", "digest": "a", "total": 100, "completed": c}
                for c in (40, 100)
            ]
            return self._lines(lines)
        if body["model"] not in self.models:
            return httpx.Response(404, json={"error": "model not found"})
        self.chats.append(body)
        if self.answers:
            text = self.answers.pop(0)
        elif "format" in body:
            first = re.search(r"\[1\] (.*)", body["messages"][1]["content"])[1]
            text = json.dumps(
                {
                    "title": f"Özet: {first[:40]}",
                    "summary": [{"text": first, "source": 1}],
                    "importance": 3,
                }
            )
        else:
            text = "## Ne oldu\nBir **olay** oldu."
        pieces = [text[i : i + 7] for i in range(0, len(text), 7)]
        return self._lines([{"message": {"content": p}} for p in pieces] + [{"done": True}])

    @staticmethod
    def _lines(items: list[dict]) -> httpx.Response:
        return httpx.Response(200, content="\n".join(json.dumps(i) for i in items).encode())


@pytest.fixture(autouse=True)
def turkish_system(monkeypatch):
    monkeypatch.setattr("app.db.settings.system_lang", lambda: "tr")


@pytest.fixture(autouse=True)
def vault(monkeypatch) -> dict:
    """Stands in for the system key store, so that tests never touch the real one."""
    store: dict = {}

    def delete(service, name):
        if store.pop(name, None) is None:
            raise PasswordDeleteError

    monkeypatch.setattr("keyring.get_password", lambda service, name: store.get(name))
    monkeypatch.setattr(
        "keyring.set_password", lambda service, name, key: store.update({name: key})
    )
    monkeypatch.setattr("keyring.delete_password", delete)
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return store


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


@pytest.fixture
def ollama() -> FakeOllama:
    return FakeOllama()


@pytest.fixture
def db(tmp_path) -> Database:
    return Database(tmp_path / "test.sqlite3")


@pytest.fixture
def service(db, web, ollama) -> Service:
    return Service(db, safe_client(httpx.MockTransport(web)), httpx.MockTransport(ollama))
