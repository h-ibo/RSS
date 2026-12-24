import json
import re
import time

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.api.server import create_app
from app.config import LOCALES_DIR, WEB_DIR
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
        "/topics", data={"name": "Tarayıcı", "keywords": "Chrome", "next": "/welcome/topics"}
    )
    client.post("/welcome/finish")
    until(lambda: "Özet: Chrome has" in client.get("/").text)
    return client


def test_first_run_to_today(ready):
    page = ready.get("/").text
    assert "Bugün 1 haber var." in page
    assert "3 haber tarandı" in page and "1 haber elendi" in page
    assert "Chrome old" not in page
    stream = ready.get("/stream").text
    assert "Chrome old" in stream and "1 haber 48 saatten eski" in stream


def test_reader_actions(ready, service, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    reader = ready.post("/article/1/open").text
    assert "Orijinal başlık" in reader and "Kaynaktaki yeri" in reader
    assert "<b hx-get" not in reader
    assert "is-read" in ready.get("/article/1/row").text
    ready.post("/article/1/visit")
    ready.post("/article/1/visit?comments=true")
    assert opened == ["https://n.test/1", "https://n.test/1/comments"]

    ready.post("/article/1/star")
    assert "Özet: Chrome has" in ready.get("/starred").text
    until(lambda: "<h2>Ne oldu</h2>" in ready.get("/article/1/reader?tab=detail").text)

    ready.post("/article/2/summarize")
    until(lambda: "Özet:" in ready.get("/article/2/row").text)
    ready.post("/article/2/hide")
    assert ready.get("/article/2/row").text.strip() == ""


def test_restore_filtered_item(ready, service):
    page = ready.get("/rejected").text
    assert "Weather report" in page and "Hiçbir konuya uymadı" in page
    with service.db.read() as session:
        item = session.exec(select(SeenItem).where(SeenItem.rejected_title.is_not(None))).one()
    path = f"/rejected/{item.source_id}/{item.key.hex()}/restore"
    assert ready.post(path).status_code == 204
    assert "Weather report" in ready.get("/stream").text
    assert "Weather report" not in ready.get("/rejected").text
    assert ready.post(path).status_code == 404


def test_search_ignores_turkish_letters(ready):
    assert "Özet: Chrome has" in ready.get("/search", params={"q": "OZET chrome"}).text
    assert "uyan haber yok" in ready.get("/search", params={"q": "yok böyle"}).text


def test_source_errors_and_delete(ready, service):
    page = ready.post("/sources", data={"url": FEED, "next": "/settings/sources"})
    assert "Bu kaynak zaten ekli." in page.text
    page = ready.post("/sources", data={"url": "file:///etc/passwd", "next": "//evil.test"})
    assert page.url.path == "/settings/sources" and "geçerli değil" in page.text
    ready.post("/sources/1/delete", data={"next": "/settings/sources"})
    with service.db.read() as session:
        for model in (Source, Article, SeenItem):
            assert session.exec(select(model)).all() == []


def test_topic_delete_hides_its_articles(ready):
    ready.post("/topics/1/delete", data={"next": "/settings/topics"})
    assert "Chrome old" not in ready.get("/stream").text


def test_model_download_and_language(client, ollama, service):
    ollama.models = []
    assert "llama3.2:3b" in client.get("/ai/status").text
    client.post("/ai/pull", data={"model": "llama3.2:3b"})
    until(lambda: "Ollama çalışıyor ve llama3.2:3b hazır." in client.get("/ai/status").text)
    assert "Deneme özeti 1 saniye sürdü" in client.post("/ai/test").text
    ollama.running = False
    assert "Ollama çalışmıyor" in client.get("/ai/status").text
    page = client.post("/settings/language", data={"lang": "en", "next": "/welcome/hello"})
    assert "Welcome to" in page.text and service.settings.summary_lang == "en"


def test_every_settings_page_and_erase(ready, service):
    for tab in ("sources", "topics", "ai", "general", "about"):
        assert ready.get(f"/settings/{tab}").status_code == 200
    assert ready.post("/data/erase").url.path == "/welcome/hello"
    assert not service.settings.onboarded


def test_both_languages_have_every_text():
    tr, en = (
        json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        for lang in ("tr", "en")
    )
    assert tr.keys() == en.keys()
    for key in tr:
        assert set(re.findall(r"{(\w+)}", tr[key])) == set(re.findall(r"{(\w+)}", en[key])), key
    files = [*WEB_DIR.rglob("*.html"), *WEB_DIR.parent.rglob("*.py")]
    used = {
        key
        for file in files
        for key in re.findall(
            r"""\bt\((?:lang, )?["']([\w.]+[\w])["'][,)]""", file.read_text("utf-8")
        )
    }
    assert used and used <= tr.keys(), used - tr.keys()


def test_provider_settings(ready, service, vault):
    page = ready.post("/ai/provider", data={"provider": "gemini", "next": "/settings/ai"}).text
    assert "Google Gemini sunucularına gönderilir" in page and "gemini-3.8-flash" in page
    form = {"model": "gemini-x", "next": "/settings/ai"}
    assert "API anahtarı girilmemiş." in ready.post("/ai/key", data=form).text
    page = ready.post("/ai/key", data=form | {"key": "secret-key"}).text
    assert vault == {"gemini": "secret-key"}
    assert "secret-key" not in page and "gemini-x" in page
    data = {"summary_lang": "en", "translated_titles": "true"}
    assert ready.post("/settings/ai", data=data).status_code == 200
    assert service.settings.summary_lang == "en" and service.settings.model == "llama3.1:8b"
    ready.post("/data/erase")
    assert vault == {}


def test_new_version_notice(ready, service, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert "Yeni sürüm var" not in ready.get("/").text
    service.update = "9.0.0"
    assert "Yeni sürüm var: 9.0.0" in ready.get("/").text
    ready.post("/update/visit")
    assert opened == ["https://github.com/h-ibo/RSS/releases/latest"]
