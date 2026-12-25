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
from tests.test_pipeline import LONG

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
    """The first-run steps: a source, a topic, the first refresh."""
    web.pages[FEED] = rss(
        {
            "title": "Chrome &lt;b hx-get='/x'&gt;fix",
            "link": "https://n.test/1",
            "description": LONG,
            "comments": "https://n.test/1/comments",
        },
        {"title": "Chrome old", "link": "https://n.test/2", "description": LONG, "hours": 90},
        {"title": "Weather report", "link": "https://n.test/3", "description": "Sun"},
    )
    assert client.get("/").url.path == "/welcome/hello"
    client.post("/sources", data={"url": FEED, "next": "/welcome/sources"})
    client.post(
        "/topics", data={"name": "Browsers", "keywords": "Chrome", "next": "/welcome/topics"}
    )
    client.post("/welcome/finish")
    until(lambda: "Summary: Chrome has" in client.get("/").text)
    return client


def test_first_run_to_today(ready):
    page = ready.get("/").text
    assert "1 story today." in page
    assert "3 stories checked" in page and "1 filtered out" in page
    assert "Chrome old" not in page
    stream = ready.get("/stream").text
    assert "Chrome old" in stream and "older than 48 hours" in stream


def test_reader_actions(ready, service, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    reader = ready.post("/article/1/open").text
    assert "Original headline" in reader and "Place in the source" in reader
    assert "<b hx-get" not in reader
    assert "is-read" in ready.get("/article/1/row").text
    ready.post("/article/1/visit")
    ready.post("/article/1/visit?comments=true")
    assert opened == ["https://n.test/1", "https://n.test/1/comments"]

    ready.post("/article/1/star")
    assert "Summary: Chrome has" in ready.get("/starred").text
    until(lambda: "<h2>What happened</h2>" in ready.get("/article/1/reader?tab=detail").text)

    ready.post("/article/2/summarize")
    until(lambda: "Summary:" in ready.get("/article/2/row").text)
    ready.post("/article/2/hide")
    assert ready.get("/article/2/row").text.strip() == ""


def test_restore_filtered_item(ready, service):
    page = ready.get("/rejected").text
    assert "Weather report" in page and "Matched no topic" in page
    with service.db.read() as session:
        item = session.exec(select(SeenItem).where(SeenItem.rejected_title.is_not(None))).one()
    path = f"/rejected/{item.source_id}/{item.key.hex()}/restore"
    assert ready.post(path).status_code == 204
    assert "Weather report" in ready.get("/stream").text
    assert "Weather report" not in ready.get("/rejected").text
    assert ready.post(path).status_code == 404


def test_search_ignores_accents(ready):
    assert "Summary: Chrome has" in ready.get("/search", params={"q": "SÜMMARY chrome"}).text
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


def test_topic_delete_hides_its_articles(ready):
    ready.post("/topics/1/delete", data={"next": "/settings/topics"})
    assert "Chrome old" not in ready.get("/stream").text


def test_model_download(client, ollama, service):
    ollama.models = []
    assert "llama3.2:3b" in client.get("/ai/status").text
    client.post("/ai/pull", data={"model": "llama3.2:3b"})
    until(lambda: "llama3.2:3b is ready." in client.get("/ai/status").text)
    assert "The test summary took 1 second" in client.post("/ai/test").text
    ollama.running = False
    assert "Ollama is not running" in client.get("/ai/status").text


def test_model_that_is_already_installed(client, ollama, service):
    ollama.models = ["qwen2.5:3b"]
    assert "already on this computer" in client.get("/ai/status").text
    page = client.post("/ai/model", data={"model": "qwen2.5:3b"}).text
    assert "qwen2.5:3b is ready" in page and service.settings.model == "qwen2.5:3b"


def test_every_settings_page_and_erase(ready, service):
    for tab in ("sources", "topics", "ai", "general", "about"):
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


def test_provider_settings(ready, service, vault):
    page = ready.post("/ai/provider", data={"provider": "gemini", "next": "/settings/ai"}).text
    assert "is sent to Google Gemini" in page and "gemini-3.8-flash" in page
    form = {"model": "gemini-x", "next": "/settings/ai"}
    assert "No API key has been entered." in ready.post("/ai/key", data=form).text
    page = ready.post("/ai/key", data=form | {"key": "secret-key"}).text
    assert vault == {"gemini": "secret-key"}
    assert "secret-key" not in page and "gemini-x" in page
    data = {"translated_titles": "true"}
    assert ready.post("/settings/ai", data=data).status_code == 200
    assert service.settings.model == "llama3.1:8b"
    ready.post("/data/erase")
    assert vault == {}


def test_new_version_notice(ready, service, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert "New version" not in ready.get("/").text
    service.updater.release = Release("9.0.0", None, [])
    assert "New version: 9.0.0" in ready.get("/").text
    assert "no installer for your system" in ready.get("/settings/updates").text
    ready.post("/update/visit")
    assert opened == ["https://github.com/h-ibo/RSS/releases/latest"]
