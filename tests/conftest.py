from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest

from app.api import views
from app.config import now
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


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    """The day began 12 hours ago, so that no test depends on the time it runs at."""
    monkeypatch.setattr(views, "day_start", lambda: now() - timedelta(hours=12))


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


@pytest.fixture
def db(tmp_path) -> Database:
    return Database(tmp_path / "test.sqlite3")


@pytest.fixture
def service(db, web) -> Service:
    return Service(db, safe_client(httpx.MockTransport(web)))
