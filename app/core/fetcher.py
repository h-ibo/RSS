"""Downloads feeds, saves the new headlines."""

import asyncio
import calendar
import io
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin

import feedparser
import httpx
from sqlmodel import Session, select

from app.config import DISCOVER_TIMEOUT, FETCH_CONCURRENCY, FUTURE_TOLERANCE, now
from app.core.identity import bare_host, clean_url, item_key
from app.db.models import Article, SeenItem, Source
from app.db.writer import Database
from app.security.sanitize import to_line
from app.security.transport import Fetched, FetchError, fetch, is_web_url

log = logging.getLogger(__name__)
FIRST_FEED_GRACE = 0.5  # seconds
FEED_PATH = re.compile(r"/(feed|rss|atom)(\.xml)?/?$", re.IGNORECASE)
ACCEPT = (
    "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/html;q=0.8, */*;q=0.5"
)


@dataclass
class Entry:
    guid: str | None
    url: str
    comments_url: str | None
    title: str
    published: datetime | None


@dataclass
class Feed:
    title: str
    site_url: str
    entries: list[Entry]


def _date(raw) -> datetime | None:
    for name in ("published_parsed", "updated_parsed", "created_parsed"):
        value = raw.get(name)
        if value:
            try:
                return datetime.fromtimestamp(calendar.timegm(value), UTC).replace(tzinfo=None)
            except (ValueError, OverflowError, OSError):
                continue
    return None


def parse_feed(body: bytes, url: str, content_type: str = "") -> Feed:
    headers = {"content-location": url}
    if content_type:
        headers["content-type"] = content_type
    # BytesIO, because feedparser would open a bare string as an address or a file.
    parsed = feedparser.parse(io.BytesIO(body), response_headers=headers)
    if not parsed.version and not parsed.entries:
        raise FetchError("not_feed")
    entries = []
    for raw in parsed.entries:
        link = raw.get("feedburner_origlink") or raw.get("link") or ""
        link = urljoin(url, link.strip())
        title = to_line(raw.get("title"))
        if not is_web_url(link) or not title:
            continue
        comments = raw.get("comments")
        entries.append(
            Entry(
                guid=raw.get("id"),
                url=clean_url(link),
                comments_url=comments if comments and is_web_url(comments) else None,
                title=title[:500],
                published=_date(raw),
            )
        )
    site = parsed.feed.get("link") or ""
    if not is_web_url(site):
        # Some feeds name no site and are served from another host, such as api.example.com.
        origins = {urljoin(entry.url, "/") for entry in entries}
        site = origins.pop() if len(origins) == 1 else ""
    return Feed(
        title=to_line(parsed.feed.get("title")) or httpx.URL(url).host,
        site_url=site,
        entries=entries,
    )


def better_title(title: str, site: str, site_name: str) -> str:
    """Replace a title such as "www.example.com - Articles" with the name of the site."""
    host = bare_host(site)
    first = title.split()[0].lower().removeprefix("www.") if title.split() else ""
    return (site_name or host) if host and first == host else title


class _FeedLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.anchors: list[str] = []
        self.site_name = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.anchors.append(a["href"])
        if tag == "meta" and "og:site_name" in (a.get("property"), a.get("name")):
            self.site_name = to_line(a.get("content"))
        if (
            tag == "link"
            and "alternate" in (a.get("rel") or "").lower().split()
            and (a.get("type") or "").lower() in ("application/rss+xml", "application/atom+xml")
            and a.get("href")
        ):
            self.links.append(a["href"])


def feed_candidates(page: Fetched, finder: _FeedLinks) -> tuple[list[str], list[str]]:
    """For a page that is not a feed: the feeds it declares, and other addresses worth a try."""
    declared = [urljoin(page.url, link) for link in finder.links[:2]]
    host = httpx.URL(page.url).host
    linked = set()
    for link in finder.anchors:
        try:
            url = httpx.URL(urljoin(page.url, link))
        except (ValueError, httpx.InvalidURL):
            continue
        if url.host == host and FEED_PATH.search(url.path) and "comment" not in url.path:
            linked.add(str(url))
    # The shortest one is the feed of the whole site, longer ones belong to its sections.
    others = [
        *sorted(linked, key=lambda u: (len(u), u))[:2],
        *(urljoin(page.url, path) for path in ("/feed", "/rss", "/rss.xml")),
    ]
    return declared, [u for u in dict.fromkeys(others) if u not in declared]


async def _parse(page: Fetched) -> Feed:
    return await asyncio.to_thread(
        parse_feed, page.body, page.url, page.headers.get("content-type", "")
    )


async def _first_feed(client: httpx.AsyncClient, urls: list[str]) -> tuple[str, Feed] | None:
    """Try all addresses at the same time; of the feeds, the earliest in the list wins.

    After the first feed the others get only a moment longer, so that a dead address costs nothing.
    """

    async def attempt(url: str) -> tuple[str, Feed] | None:
        try:
            page = await fetch(client, url, {"Accept": ACCEPT})
            return page.url, await _parse(page)
        except FetchError:
            return None

    tasks = [asyncio.create_task(attempt(url)) for url in urls]
    try:
        for finished in asyncio.as_completed(tasks):
            if await finished:
                await asyncio.wait(tasks, timeout=FIRST_FEED_GRACE)
                break
        return next((t.result() for t in tasks if t.done() and t.result()), None)
    finally:
        for task in tasks:
            task.cancel()


def _read_links(page: Fetched) -> _FeedLinks:
    finder = _FeedLinks()
    finder.feed(page.body.decode("utf-8", "replace"))
    return finder


async def _discover(client: httpx.AsyncClient, url: str) -> tuple[str, Feed]:
    page = await fetch(client, url, {"Accept": ACCEPT})
    try:
        feed = await _parse(page)
        feed.title = better_title(feed.title, feed.site_url, "")
        return page.url, feed
    except FetchError as exc:
        not_feed = exc
    finder = await asyncio.to_thread(_read_links, page)
    declared, others = feed_candidates(page, finder)
    found = await _first_feed(client, declared) or await _first_feed(client, others)
    if not found:
        raise not_feed
    address, feed = found
    feed.site_url = page.url  # the page that the person knows
    feed.title = better_title(feed.title, page.url, finder.site_name)
    return address, feed


async def discover(client: httpx.AsyncClient, url: str) -> tuple[str, Feed]:
    """Accepts a feed address or an ordinary page that links to its feed."""
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    if not is_web_url(url):
        raise FetchError("bad_url")
    try:
        async with asyncio.timeout(DISCOVER_TIMEOUT):
            return await _discover(client, url)
    except TimeoutError as exc:
        raise FetchError("timeout") from exc


def store(session: Session, source: Source, feed: Feed) -> int:
    """Save the unseen items of one feed. Returns how many there were."""
    moment = now()
    seen = {
        s.key: s
        for s in session.exec(select(SeenItem).where(SeenItem.source_id == source.id)).all()
    }
    added = 0
    for entry in feed.entries:
        key = item_key(source.id, entry.guid, entry.url)
        if item := seen.get(key):
            item.last_seen = moment
            continue
        seen[key] = SeenItem(source_id=source.id, key=key, first_seen=moment, last_seen=moment)
        session.add(seen[key])
        estimated = entry.published is None or entry.published > moment + FUTURE_TOLERANCE
        session.add(
            Article(
                source_id=source.id,
                seen_key=key,
                guid=entry.guid,
                url=entry.url,
                comments_url=entry.comments_url,
                title=entry.title,
                published_at=moment if estimated else min(entry.published, moment),
                date_estimated=estimated,
            )
        )
        added += 1
    source.last_success = moment
    session.add(source)
    return added


async def refresh_source(client: httpx.AsyncClient, db: Database, source: Source) -> int:
    """Update one source. A failure is recorded on the source and stops nothing else."""
    headers = {"Accept": ACCEPT}
    if source.etag:
        headers["If-None-Match"] = source.etag
    if source.last_modified:
        headers["If-Modified-Since"] = source.last_modified
    feed = error = None
    page = None
    try:
        page = await fetch(client, source.feed_url, headers)
        if page.status != 304:
            feed = await _parse(page)
    except FetchError as exc:
        error = exc.code
    except Exception:
        log.exception("Feed could not be read: source %s", source.id)
        error = "not_feed"

    def save() -> int:
        with db.write() as session:
            row = session.get(Source, source.id)
            if row is None:  # deleted while it was being downloaded
                return 0
            row.last_attempt = now()
            row.last_error = error
            if error:
                row.error_count += 1
                row.failing_since = row.failing_since or row.last_attempt
                session.add(row)
                return 0
            row.error_count = 0
            row.failing_since = None
            session.add(row)
            if feed is None:
                return 0
            row.site_url = row.site_url or feed.site_url
            count = store(session, row, feed)
            row.etag = page.headers.get("etag")
            row.last_modified = page.headers.get("last-modified")
            return count

    return await asyncio.to_thread(save)


async def refresh_all(client: httpx.AsyncClient, db: Database, on_step) -> int:
    """Update every enabled source, at most 8 at a time. Returns the number of new headlines.

    `on_step(done, total)` reports the progress."""

    def enabled() -> list[Source]:
        with db.read() as session:
            return list(session.exec(select(Source).where(Source.enabled)).all())

    sources = await asyncio.to_thread(enabled)
    limit = asyncio.Semaphore(FETCH_CONCURRENCY)
    done = 0
    on_step(0, len(sources))

    async def one(source: Source) -> int:
        nonlocal done
        async with limit:
            count = await refresh_source(client, db, source)
        done += 1
        on_step(done, len(sources))
        return count

    return sum(await asyncio.gather(*(one(s) for s in sources)))
