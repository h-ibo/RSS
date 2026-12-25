import json
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.api.server import create_app
from app.config import LOCALES_DIR, WEB_DIR
from app.core.version import Release
from app.db.models import Article, SeenItem, Source
from tests.conftest import rss

FEED = "https://news.test/feed"


@pytest.fixture
def client(service):
    with TestClient(create_app(service), base_url="http://127.0.0.1") as client:
        client.get(f"/?t={service.gate.new_code()}")
        yield client


def until(check):
    for _ in range(300):
        if result := check():
            return result
        time.sleep(0.01)
    raise AssertionError("it did not happen in time")


@pytest.fixture
def ready(client, web):
    """The first-run steps: a source, then the first refresh."""
    web.pages[FEED] = rss(
        {
            "title": "Chrome &lt;b hx-get='/x'&gt;fix",
            "link": "https://n.test/1",
            "description": "Not shown anywhere",
            "comments": "https://n.test/1/comments",
        },
        {"title": "Chrome old", "link": "https://n.test/2", "hours": 90},
        {"title": "Weather report", "link": "https://n.test/3", "hours": 2},
    )
    assert client.get("/").url.path == "/welcome/hello"
    client.post("/sources", data={"url": FEED, "next": "/welcome/sources"})
    client.post("/welcome/finish")
    until(lambda: "Weather report" in client.get("/").text)
    return client


def test_first_run_to_today(ready):
    page = ready.get("/").text
    assert "2 headlines today" in page and "Not shown anywhere" not in page
    assert page.index("Chrome") < page.index("Weather report")
    assert "Chrome old" not in page and "<b hx-get" not in page
    assert "Chrome old" in ready.get("/stream").text


def test_only_one_source(ready, web, service):
    web.pages["https://b.test/feed"] = rss({"title": "Second", "link": "https://b.test/1"})
    ready.post("/sources", data={"url": "https://b.test/feed", "next": "/settings/sources"})
    until(lambda: "3 headlines today" in ready.get("/").text)
    page = ready.get("/source/2").text
    assert "Second" in page and "1 headline today" in page and "Weather report" not in page
    assert ready.get("/source/9").status_code == 404
    ready.post("/sources/1/toggle", data={"next": "/settings/sources"})
    assert "1 headline today" in ready.get("/").text


def test_article_actions(ready, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert "is-read" not in ready.get("/article/1/row").text
    assert ready.post("/article/1/open").status_code == 204
    assert "is-read" in ready.get("/article/1/row").text
    ready.post("/article/1/open?comments=true")
    assert opened == ["https://n.test/1", "https://n.test/1/comments"]
    assert ready.post("/article/2/open?comments=true").status_code == 404
    ready.post("/article/1/read")
    assert "is-read" not in ready.get("/article/1/row").text

    ready.post("/article/2/star")
    assert "Chrome old" in ready.get("/starred").text
    ready.post("/article/1/hide")
    assert ready.get("/article/1/row").text.strip() == ""
    assert "1 headline today" in ready.get("/").text


def test_search_ignores_accents(ready):
    assert "Weather report" in ready.get("/search", params={"q": "WEÄTHER"}).text
    assert "No news matches" in ready.get("/search", params={"q": "nothing like it"}).text


def test_source_errors_and_delete(ready, service):
    page = ready.post("/sources", data={"url": FEED, "next": "/settings/sources"})
    assert "already been added" in page.text
    page = ready.post("/sources", data={"url": "file:///etc/passwd", "next": "//evil.test"})
    assert page.url.path == "/settings/sources" and "not valid" in page.text
    ready.post("/sources/1/delete", data={"next": "/settings/sources"})
    with service.db.read() as session:
        for model in (Source, Article, SeenItem):
            assert session.exec(select(model)).all() == []


def test_icon_is_there_as_soon_as_a_source_is_added(client, web):
    web.pages[FEED] = rss({"title": "A", "link": "https://news.test/1"})
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    icon = httpx.Response(200, content=png)
    web.pages["https://example.com/favicon.ico"] = icon  # the site that the feed names
    page = client.post("/sources", data={"url": FEED, "next": "/welcome/sources"})
    assert "Test Feed" in page.text
    until(lambda: client.get("/sources/1/icon").status_code == 200)
    assert 'src="/sources/1/icon"' in client.get("/welcome/sources").text
    assert client.get("/sources/1/icon").content == png


def test_every_settings_page_and_erase(ready, service):
    for tab in ("sources", "general", "updates", "about"):
        assert ready.get(f"/settings/{tab}").status_code == 200
    assert ready.post("/data/erase").url.path == "/welcome/hello"
    assert not service.settings.onboarded


def test_every_text_exists():
    texts = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    files = [*WEB_DIR.rglob("*.html"), *WEB_DIR.parent.rglob("*.py")]
    used = {
        key
        for file in files
        for key in re.findall(r"""\bt\(["']([\w.]+[\w])["'][,)]""", file.read_text("utf-8"))
    }
    assert used and used <= texts.keys(), used - texts.keys()


def test_new_version_notice(ready, service, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert "New version" not in ready.get("/").text
    service.updater.release = Release("9.0.0", None, [])
    assert "New version: 9.0.0" in ready.get("/").text
    assert "no installer for your system" in ready.get("/settings/updates").text
    ready.post("/update/visit")
    assert opened == ["https://github.com/h-ibo/RSS/releases/latest"]
