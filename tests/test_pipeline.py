import asyncio
import re
import time
from datetime import datetime, timedelta

import httpx
import pytest
from sqlmodel import select

from app.api import views
from app.config import now
from app.core import fetcher
from app.core.retention import clean
from app.db.models import Article, SeenItem, Setting, Source
from app.db.settings import load_settings
from app.security.transport import FetchError, safe_client
from tests.conftest import rss

FEED = "https://news.test/feed"


def setup(service, url=FEED):
    with service.db.write() as session:
        session.add(Source(name="News", feed_url=url))


def refresh(service):
    asyncio.run(fetcher.refresh_all(service.client, service.db, lambda *a: None))


def all_of(service, model):
    with service.db.read() as session:
        return list(session.exec(select(model)).all())


def test_every_headline_is_kept_with_its_date(service, web):
    setup(service)
    web.pages[FEED] = rss(
        {"title": "New", "link": "https://n.test/1", "hours": 2},
        {"title": "Old", "link": "https://n.test/2", "hours": 100},
        {"title": "Undated", "link": "https://n.test/3", "hours": None},
        {"title": "Future", "link": "https://n.test/4", "hours": -72},
        {"title": "Time zone", "link": "https://n.test/5", "hours": -5},
    )
    refresh(service)
    found = {a.title: a for a in all_of(service, Article)}
    assert len(found) == 5 and all(a.published_at <= now() for a in found.values())
    assert {title for title, a in found.items() if a.date_estimated} == {"Undated", "Future"}
    with service.db.read() as session:
        today = [row.article.title for row in views.today(session)["rows"]]
    assert len(today) == 4 and "Old" not in today


def test_day_starts_at_local_midnight(monkeypatch):
    monkeypatch.undo()
    start = views.day_start()
    assert views.local_day(start) == datetime.now().astimezone().date()
    assert views.local_day(start - timedelta(seconds=1)) < views.local_day(start)


def test_list_is_redrawn_for_new_headlines_and_a_new_day(service, web):
    setup(service)
    web.pages[FEED] = rss({"title": "A", "link": "https://n.test/1"})
    events = []
    service.broker.publish = lambda name, **data: events.append(name)
    service.find_icons = lambda: asyncio.sleep(0)

    def lists() -> int:
        events.clear()
        asyncio.run(service.refresh())
        return events.count("list")

    assert (lists(), lists()) == (1, 0)
    service._refreshed_on -= timedelta(days=1)
    assert (lists(), lists()) == (1, 0)


def test_items_are_not_added_twice(service, web):
    setup(service)
    item = {"title": "Chrome", "link": "https://n.test/1?utm_source=a", "guid": "g1"}
    web.pages[FEED] = rss(item, item)
    refresh(service)
    web.pages[FEED] = rss(item | {"title": "Chrome edited", "link": "https://n.test/moved"})
    refresh(service)
    assert [a.title for a in all_of(service, Article)] == ["Chrome"]


def test_not_modified_keeps_the_last_download_time(service, web):
    setup(service)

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
    setup(service)
    with service.db.write() as session:
        session.add(Source(name="Broken", feed_url="https://broken.test/feed"))
        session.add(Source(name="Page", feed_url="https://page.test/feed"))
    web.pages[FEED] = rss({"title": "Chrome", "link": "https://n.test/1"})
    web.pages["https://page.test/feed"] = b"<html><body>hello</body></html>"
    refresh(service)
    errors = {s.name: (s.last_error, s.error_count) for s in all_of(service, Source)}
    assert errors == {"News": (None, 0), "Broken": ("http_status", 1), "Page": ("not_feed", 1)}
    assert len(all_of(service, Article)) == 1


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
            session.add(SeenItem(source_id=source.id, key=b"k" * 16, first_seen=old, last_seen=old))
        for n, (days, starred) in enumerate([(40, False), (40, True), (10, False), (1, False)]):
            session.add(
                Article(
                    source_id=active.id, seen_key=bytes([n]) * 16, url="u", title=str(n),
                    published_at=moment, starred=starred,
                    created_at=moment - timedelta(days=days),
                )
            )  # fmt: skip
    with service.db.write() as session:
        clean(session, keep_days=30)
    # The quiet source was last read 100 days ago, so its own clock has not moved.
    assert [s.source_id for s in all_of(service, SeenItem)] == [quiet.id]
    assert [a.title for a in all_of(service, Article)] == ["1", "2", "3"]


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
