import asyncio
import json
import sqlite3

import httpx
import httpx2
import pytest
from keyring.errors import NoKeyringError
from sqlmodel import select

from app.config import REPOSITORY, ROOT, VERSION
from app.core.icons import find_icon, image_type
from app.core.version import RELEASES_API, newer_version
from app.db.models import Source, Summary
from app.db.writer import SCHEMA_VERSION, Database
from app.llm.anthropic import AnthropicSummarizer
from app.llm.ollama import OllamaSummarizer
from app.llm.openai import OpenAISummarizer
from app.llm.schemas import CATEGORIES, ShortSummary
from app.llm.summarizer import LLMBadOutput, LLMUnavailable
from app.security.keys import KeyStore
from tests.conftest import rss
from tests.test_pipeline import FEED, LONG, all_of, run_service, setup

ANSWER = json.dumps(
    {
        "title": "Headline",
        "summary": [{"text": "One sentence.", "source": 1}],
        "category": "critical_hole",
    }
)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def openai_stream(text=ANSWER, finish="stop") -> bytes:
    chunks = [
        {"choices": [{"delta": {"content": text[i : i + 9]}}]} for i in range(0, len(text), 9)
    ]
    chunks.append({"choices": [{"delta": {}, "finish_reason": finish}]})
    chunks.append({"choices": [], "usage": {"total_tokens": 150}})
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def openai(answer):
    seen = []

    def handler(request):
        seen.append(request)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, content=answer)

    return OpenAISummarizer("sk-test", "m", transport=httpx.MockTransport(handler)), seen


def anthropic_stream(text=ANSWER, stop="end_turn") -> bytes:
    usage = {"input_tokens": 100, "output_tokens": 1}
    message = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage,
    }  # fmt: skip
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": text},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop, "stop_sequence": None},
            "usage": {"output_tokens": 50},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def claude(answer, status=200):
    seen = []

    def handler(request):
        seen.append(request)
        kind = "text/event-stream" if status == 200 else "application/json"
        return httpx2.Response(status, content=answer, headers={"content-type": kind})

    llm = AnthropicSummarizer("sk-test", "claude-haiku-5-5", httpx2.MockTransport(handler))
    return llm, seen


def summarize(llm):
    return asyncio.run(llm.short_summary(["One sentence."]))


def test_openai_request_and_answer():
    llm, seen = openai(openai_stream())
    assert summarize(llm).title == "Headline"
    assert llm.tokens == 150
    assert seen[0].headers["authorization"] == "Bearer sk-test"
    body = json.loads(seen[0].content)
    assert body["response_format"]["json_schema"]["strict"] is True
    assert "sk-test" not in seen[0].content.decode()


@pytest.mark.parametrize(
    ("status", "text", "code"),
    [
        (401, "", "bad_key"),
        (400, "API key not valid. Please pass a valid API key.", "bad_key"),
        (404, "", "model_not_found"),
        (429, "", "rate_limit"),
        (500, "", "api_error"),
    ],
)
def test_openai_errors(status, text, code):
    llm, _ = openai(httpx.Response(status, text=text))
    with pytest.raises(LLMUnavailable) as error:
        summarize(llm)
    assert error.value.code == code


def test_cut_off_answers_are_not_used():
    llm, _ = openai(openai_stream(finish="length"))
    with pytest.raises(LLMBadOutput):
        summarize(llm)
    llm, _ = claude(anthropic_stream(stop="refusal"))
    with pytest.raises(LLMBadOutput):
        summarize(llm)


def test_anthropic_request_and_answer(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.test")
    llm, seen = claude(anthropic_stream())
    assert summarize(llm).importance == 4
    assert llm.tokens == 150
    assert str(seen[0].url) == "https://api.anthropic.com/v1/messages"
    body = json.loads(seen[0].content)
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in body


def test_anthropic_wrong_key():
    error = {"type": "error", "error": {"type": "authentication_error", "message": "invalid"}}
    llm, _ = claude(json.dumps(error).encode(), 401)
    with pytest.raises(LLMUnavailable) as raised:
        summarize(llm)
    assert raised.value.code == "bad_key"


def test_key_store(vault, monkeypatch):
    store = KeyStore()
    assert store.load("openai") is None
    assert store.save("openai", "k1") and vault == {"openai": "k1"}
    assert KeyStore().load("openai") == "k1"
    store.delete("openai")
    assert vault == {} and store.load("openai") is None

    def broken(*args):
        raise NoKeyringError

    monkeypatch.setattr("keyring.set_password", broken)
    monkeypatch.setattr("keyring.get_password", broken)
    assert store.save("openai", "k2") is False
    assert store.load("openai") == "k2"  # only until the app closes
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert store.load("gemini") == "from-env"


def test_service_with_an_api_provider(service, web, vault):
    vault["openai"] = "sk-test"
    service.update_settings(provider="openai")
    service._llm_transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=openai_stream())
    )
    setup(service, "Chrome")
    web.pages[FEED] = rss(
        *(
            {"title": f"Chrome {n}", "link": f"https://n.test/{n}", "description": LONG}
            for n in range(6)
        )
    )
    run_service(service)
    assert {s.model for s in all_of(service, Summary)} == {"gpt-6-luna"}
    assert len(all_of(service, Summary)) == 6
    assert service.settings.tokens_used == 6 * 150


def test_missing_key_is_reported(service, web):
    service.update_settings(provider="anthropic")
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1", "description": LONG})
    run_service(service)
    assert service.queue.problem == "key_missing"
    assert service.progress()["text"] == "No API key has been entered."


def test_icon_from_page_then_favicon(service, web):
    web.pages["https://a.test/"] = b"<html><head><link rel='icon' href='/i.svg'></head></html>"
    web.pages["https://a.test/i.svg"] = b"<svg onload='x()'/>"
    web.pages["https://a.test/favicon.ico"] = httpx.Response(200, content=PNG)
    assert asyncio.run(find_icon(service.client, "https://a.test/")) == (PNG, "image/png")
    assert asyncio.run(find_icon(service.client, "https://b.test/")) is None
    assert image_type(b"<html>") is None


@pytest.mark.parametrize(
    ("tag", "expected"),
    [("v0.2.0", "0.2.0"), ("v0.10.0", "0.10.0"), ("v0.1.0", None), ("nightly", None)],
)
def test_newer_version(service, web, tag, expected):
    web.pages[RELEASES_API] = json.dumps({"tag_name": tag}).encode()
    assert asyncio.run(newer_version(service.client, "0.1.0")) == expected


def test_no_release_yet(service):
    assert asyncio.run(newer_version(service.client)) is None
    assert REPOSITORY.count("/") == 1


def test_version_is_the_same_everywhere():
    assert f'version = "{VERSION}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_database_from_the_first_version_is_upgraded(tmp_path):
    path = tmp_path / "old.sqlite3"
    Database(path).engine.dispose()
    raw = sqlite3.connect(path)
    for column in ("icon", "icon_type", "icon_checked"):
        raw.execute(f"ALTER TABLE source DROP COLUMN {column}")
    raw.execute(
        "INSERT INTO source (name, feed_url, site_url, enabled, added_at, error_count)"
        " VALUES ('Old', 'https://o.test', '', 1, '2026-12-24 10:00:00.000000', 0)"
    )
    raw.execute("PRAGMA user_version=1")
    raw.commit()
    raw.close()
    db = Database(path)
    with db.read() as session:
        assert session.exec(select(Source)).one().icon is None
        assert (
            session.connection().exec_driver_sql("PRAGMA user_version").scalar() == SCHEMA_VERSION
        )


def test_summary_in_the_wrong_language_is_asked_again(ollama):
    def answer(text):
        summary = [{"text": text, "source": 1}]
        return json.dumps({"title": "T", "summary": summary, "category": "other_news"})

    turkish = "Şirket bu açığı kapattı ve bütün kullanıcılar için bir güncelleme yayımladı."
    ollama.answers = [answer(turkish), answer("The bug is fixed.")]
    llm = OllamaSummarizer("http://x", "llama3.1:8b", httpx.MockTransport(ollama))
    result = asyncio.run(llm.short_summary([turkish]))
    assert result.summary[0].text == "The bug is fixed."
    assert "not in English" in ollama.chats[1]["messages"][1]["content"]
    ollama.answers = [answer(turkish)] * 2
    assert asyncio.run(llm.short_summary([turkish])).summary[0].text == turkish


def test_category_becomes_importance():
    answer = json.loads(ANSWER)
    found = [ShortSummary(**answer | {"category": name}).importance for name in CATEGORIES]
    assert found == [5, 4, 3, 2, 1]


def test_category_is_cut_from_the_headline():
    answer = json.loads(ANSWER)
    title = "Other news: 5 things"
    assert ShortSummary(**answer | {"title": title}).title == "5 things"
    assert ShortSummary(**answer | {"title": "Review: a laptop"}).title == "Review: a laptop"
