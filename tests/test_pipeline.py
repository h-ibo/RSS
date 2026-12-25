import asyncio
import json
import re
import time
from datetime import timedelta

import httpx
import pytest
from sqlmodel import select

from app.config import now
from app.core import fetcher
from app.core.queue import NEW, STARRED, USER, Job, SummaryQueue
from app.core.retention import clean
from app.db.models import Article, SeenItem, Setting, Source, Summary, Topic
from app.db.settings import load_settings
from app.security.transport import FetchError, safe_client
from tests.conftest import rss

FEED = "https://news.test/feed"
LONG = "Chrome has a serious bug that was fixed today. " * 12


def setup(service, *keywords, url=FEED):
    with service.db.write() as session:
        session.add(Source(name="News", feed_url=url))
        session.add(Topic(name="T", keywords=list(keywords or ["Chrome"])))


def refresh(service):
    asyncio.run(fetcher.refresh_all(service.client, service.db, lambda *a: None))


def all_of(service, model):
    with service.db.read() as session:
        return list(session.exec(select(model)).all())


async def wait_idle(service):
    for _ in range(500):
        await asyncio.sleep(0.01)
        if not service.queue._waiting and not service.queue.active and not service.refreshing:
            return
    raise AssertionError("the queue did not finish")


def run_service(service, *steps):
    """Start the service, refresh, then run each step and wait for the queue after it."""

    async def run():
        service.start()
        await service.refresh()
        await wait_idle(service)
        for step in steps:
            if (work := step()) is not None:
                await work
            await wait_idle(service)
        await service.stop()

    asyncio.run(run())


def test_filter_and_dates(service, web):
    setup(service, "Chrome")
    web.pages[FEED] = rss(
        {"title": "Chrome new", "link": "https://n.test/1", "hours": 2},
        {"title": "Chrome old", "link": "https://n.test/2", "hours": 100},
        {"title": "Chrome undated", "link": "https://n.test/3", "hours": None},
        {"title": "Chrome future", "link": "https://n.test/4", "hours": -72},
        {"title": "Chrome time zone", "link": "https://n.test/5", "hours": -5},
        {"title": "Weather", "link": "https://n.test/6"},
    )
    refresh(service)
    found = {a.title: a for a in all_of(service, Article)}
    assert "Weather" not in found
    assert (found["Chrome new"].status, found["Chrome new"].unsummarized) == ("new", False)
    assert (found["Chrome old"].status, found["Chrome old"].unsummarized) == ("read", True)
    # On the first scan an undated item counts as old.
    assert (found["Chrome undated"].status, found["Chrome undated"].unsummarized) == ("read", True)
    assert found["Chrome future"].date_estimated
    assert not found["Chrome time zone"].date_estimated
    assert all(a.published_at <= now() for a in found.values())
    rejected = [s for s in all_of(service, SeenItem) if s.rejected_title]
    assert [(s.rejected_title, s.reject_reason) for s in rejected] == [("Weather", "no_topic")]


def test_old_items_after_a_break_stay_unread_but_unsummarized(service, web):
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome 1", "link": "https://n.test/1"})
    refresh(service)
    web.pages[FEED] = rss({"title": "Chrome 2", "link": "https://n.test/2", "hours": 100})
    refresh(service)
    second = next(a for a in all_of(service, Article) if a.title == "Chrome 2")
    assert (second.status, second.unsummarized) == ("new", True)


def test_items_are_not_added_twice(service, web):
    setup(service, "Chrome")
    item = {"title": "Chrome", "link": "https://n.test/1?utm_source=a", "guid": "g1"}
    web.pages[FEED] = rss(item, item)
    refresh(service)
    web.pages[FEED] = rss(item | {"title": "Chrome edited", "link": "https://n.test/moved"})
    refresh(service)
    assert [a.title for a in all_of(service, Article)] == ["Chrome"]


def test_not_modified_keeps_the_last_download_time(service, web):
    setup(service, "Chrome")

    def page(request):
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=rss(), headers={"etag": '"v1"'})

    web.pages[FEED] = page
    refresh(service)
    first = all_of(service, Source)[0]
    refresh(service)
    second = all_of(service, Source)[0]
    assert second.last_success == first.last_success
    assert second.last_attempt > first.last_attempt


def test_one_broken_source_does_not_stop_the_others(service, web):
    setup(service, "Chrome")
    with service.db.write() as session:
        session.add(Source(name="Broken", feed_url="https://broken.test/feed"))
        session.add(Source(name="Page", feed_url="https://page.test/feed"))
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1"})
    web.pages["https://page.test/feed"] = b"<html><body>hello</body></html>"
    refresh(service)
    errors = {s.name: (s.last_error, s.error_count) for s in all_of(service, Source)}
    assert errors == {"News": (None, 0), "Broken": ("http_status", 1), "Page": ("not_feed", 1)}
    assert len(all_of(service, Article)) == 1


def test_topic_added_later_finds_items_that_were_filtered_out(service, web):
    setup(service, "Chrome")
    web.pages[FEED] = rss(
        {"title": "Chrome", "link": "https://n.test/1"},
        {"title": "Laptop", "link": "https://n.test/2", "description": "Firefox inside"},
    )
    refresh(service)
    with service.db.write() as session:
        session.add(Topic(name="F", keywords=["Firefox"]))
        session.flush()
        fetcher.rematch(session, list(session.exec(select(Topic)).all()))
    refresh(service)
    assert {a.title for a in all_of(service, Article)} == {"Chrome", "Laptop"}
    assert not [s for s in all_of(service, SeenItem) if s.rejected_title]


def test_feed_is_found_from_a_page(service, web):
    web.pages["https://site.test"] = (
        b"<html><head><link rel='alternate' type='application/rss+xml' href='/rss'></head></html>"
    )
    web.pages["https://site.test/rss"] = rss(title="Site")
    url, feed = asyncio.run(fetcher.discover(service.client, "site.test"))
    assert (url, feed.title) == ("https://site.test/rss", "Site")


def test_feed_is_found_from_an_ordinary_link(service, web):
    web.pages["https://site.test"] = (
        b"<html><a href='http://[bad'>x</a><a href='/ai/feed/'>AI</a><a href='/feed/'>RSS</a>"
        b"<a href='https://other.test/rss'>other</a><a href='/comments/feed/'>c</a></html>"
    )
    web.pages["https://site.test/feed/"] = rss(title="Whole site")
    web.pages["https://site.test/ai/feed/"] = rss(title="Section")
    url, feed = asyncio.run(fetcher.discover(service.client, "site.test"))
    assert (url, feed.title) == ("https://site.test/feed/", "Whole site")


def test_feed_on_another_host_keeps_the_site(service, web):
    web.pages["https://www.reg.test"] = (
        b"<html><meta property='og:site_name' content='The Reg'>"
        b"<link rel='alternate' type='application/rss+xml' href='https://api.reg.test/a'></html>"
    )
    item = {"title": "A", "link": "https://www.reg.test/a/1"}
    feed_body = rss(item, title="www.reg.test - Articles")
    web.pages["https://api.reg.test/a"] = feed_body
    url, feed = asyncio.run(fetcher.discover(service.client, "www.reg.test"))
    assert url == "https://api.reg.test/a"
    assert (feed.title, feed.site_url) == ("The Reg", "https://www.reg.test")
    no_site = re.sub(rb"<link>https?://[^<]*</link>", b"", feed_body, count=1)
    assert fetcher.parse_feed(no_site, url).site_url == "https://www.reg.test/"


def test_feed_is_found_at_the_usual_address(service, web):
    web.pages["https://site.test"] = b"<html><p>Nothing here</p></html>"
    web.pages["https://site.test/rss"] = rss(title="Site")
    assert asyncio.run(fetcher.discover(service.client, "site.test"))[0] == "https://site.test/rss"
    del web.pages["https://site.test/rss"]
    with pytest.raises(FetchError, match="not_feed"):
        asyncio.run(fetcher.discover(service.client, "site.test"))


def test_retention(service):
    moment = now()
    with service.db.write() as session:
        active = Source(name="A", feed_url="a", last_success=moment)
        quiet = Source(name="Q", feed_url="q", last_success=moment - timedelta(days=100))
        session.add(active)
        session.add(quiet)
        session.flush()
        old = moment - timedelta(days=100)
        for source in (active, quiet):
            session.add(
                SeenItem(
                    source_id=source.id, key=b"k" * 16, first_seen=old, last_seen=old,
                    rejected_title="x",
                )
            )  # fmt: skip
        for n, (days, starred) in enumerate([(40, False), (40, True), (10, False), (1, False)]):
            session.add(
                Article(
                    source_id=active.id, seen_key=bytes([n]) * 16, url="u", title=str(n),
                    full_text="text", published_at=moment, starred=starred,
                    created_at=moment - timedelta(days=days),
                )
            )  # fmt: skip
    with service.db.write() as session:
        clean(session, keep_days=30)
    # The quiet source was last read 100 days ago, so its own clock has not moved.
    seen = all_of(service, SeenItem)
    assert [(s.source_id, s.rejected_title) for s in seen] == [(quiet.id, None)]
    texts = {a.title: a.full_text for a in all_of(service, Article)}
    assert texts == {"1": "text", "2": None, "3": "text"}


def test_summary_from_feed_text(service, web, ollama):
    setup(service, "Chrome")
    web.pages[FEED] = rss(
        {"title": "Chrome fix", "link": "https://n.test/1", "description": LONG},
        {"title": "Chrome old", "link": "https://n.test/2", "description": LONG, "hours": 90},
    )
    run_service(service)
    (summary,) = all_of(service, Summary)
    assert summary.sentences[0]["status"] == "located"
    assert summary.sentences[0]["quote"].startswith("Chrome has a serious bug")
    article = next(a for a in all_of(service, Article) if a.id == summary.article_id)
    assert (article.title, article.importance) == ("Chrome fix", 3)
    assert "https://n.test/1" not in [str(r.url) for r in web.requests]
    chat = ollama.chats[0]
    assert chat["options"] == {"num_ctx": 8192, "temperature": 0}
    assert chat["format"]["required"] == ["title", "summary", "category"]


def test_short_feed_text_downloads_the_page(service, web, ollama):
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1", "description": "Short."})
    paragraphs = "".join(f"<p>Paragraph {i}: {LONG}</p>" for i in range(3))
    web.pages["https://n.test/1"] = (
        f"<html><body><nav>Menu</nav><article><h1>Chrome</h1>{paragraphs}</article></body></html>"
    ).encode()
    run_service(service)
    (article,) = all_of(service, Article)
    assert "Paragraph 2" in article.full_text and not article.preview_only
    assert "Paragraph 0" in ollama.chats[0]["messages"][1]["content"]


def test_invalid_answer_is_asked_again_once(service, web, ollama):
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1", "description": LONG})
    bad = json.dumps({"title": "x", "summary": [{"text": "x", "source": 1}], "category": "urgent"})
    ollama.answers = [bad]
    run_service(service)
    assert len(all_of(service, Summary)) == 1 and len(ollama.chats) == 2


def test_two_invalid_answers_leave_no_summary(service, web, ollama):
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1", "description": LONG})
    ollama.answers = ["not json", "still not json"]
    run_service(service)
    assert all_of(service, Summary) == []
    assert all_of(service, Article)[0].summary_error == "bad_output"


def test_without_ollama_news_still_arrives_and_is_summarized_later(service, web, ollama):
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1", "description": LONG})
    ollama.running = False
    states = []

    def back():
        states.append((len(all_of(service, Article)), service.queue.problem))
        ollama.running = True
        return service.refresh()

    run_service(service, back)
    assert states == [(1, "llm_unavailable")]
    assert len(all_of(service, Summary)) == 1


def test_detailed_text(service, web, ollama):
    setup(service, "Chrome")
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1", "description": LONG})
    events = []
    publish = service.broker.publish
    service.broker.publish = lambda name, **data: (events.append(name), publish(name, **data))

    def ask():
        article = all_of(service, Article)[0]
        service.queue.submit(Job("detailed", article.id), USER, article.published_at)

    run_service(service, ask)
    detailed = next(s for s in all_of(service, Summary) if s.kind == "detailed")
    assert detailed.text == "## What happened\nAn **event** happened."
    assert "detail" in events and not service.partial


def test_queue_order_and_battery():
    done = []
    unplugged = True

    async def run():
        async def handler(job):
            done.append(job.article_id)

        queue = SummaryQueue(handler, lambda: None, lambda: unplugged)
        moment = now()
        for number, priority, hours in [(1, STARRED, 0), (2, NEW, 5), (3, NEW, 1), (4, USER, 90)]:
            queue.submit(Job("short", number), priority, moment - timedelta(hours=hours))
        queue.submit(Job("short", 2), USER, moment - timedelta(hours=5))  # raised
        task = asyncio.create_task(queue.run())
        await asyncio.sleep(0.05)
        assert done == [2, 4] and queue.paused
        nonlocal unplugged
        unplugged = False
        queue._wake.set()
        await asyncio.sleep(0.05)
        task.cancel()

    asyncio.run(run())
    assert done == [2, 4, 3, 1]


def test_settings_of_an_earlier_version_are_ignored(db):
    with db.write() as session:
        session.add(Setting(key="summary_lang", value='"tr"'))
        session.add(Setting(key="keep_days", value="7"))
    assert load_settings(db).keep_days == 7


class SlowSite(httpx.AsyncBaseTransport):
    """Answers the front page and the addresses in `feeds`; every other address never answers."""

    def __init__(self, front: bytes, **feeds: bytes) -> None:
        self.front = front
        self.feeds = feeds

    async def handle_async_request(self, request):
        path = request.url.path.strip("/")
        if path and path not in self.feeds:
            await asyncio.sleep(60)
        return httpx.Response(200, content=self.feeds.get(path, self.front))


def test_slow_addresses_do_not_hold_up_a_feed(monkeypatch):
    site = SlowSite(b"<html></html>", rss=rss(title="Found"))
    started = time.monotonic()
    url, feed = asyncio.run(fetcher.discover(safe_client(site), "slow.test"))
    assert (url, feed.title) == ("https://slow.test/rss", "Found")
    assert time.monotonic() - started < 2


def test_finding_a_feed_has_a_time_limit(monkeypatch):
    monkeypatch.setattr("app.core.fetcher.DISCOVER_TIMEOUT", 0.2)
    with pytest.raises(FetchError, match="timeout"):
        asyncio.run(fetcher.discover(safe_client(SlowSite(b"<html></html>")), "slow.test"))
