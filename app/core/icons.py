"""Site icons: downloaded through the guarded client and served from the database."""

import asyncio
from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx
from sqlmodel import and_, or_, select

from app.config import FETCH_CONCURRENCY, now
from app.db.models import Source
from app.db.writer import Database
from app.security.transport import FetchError, fetch

MAX_ICON = 200 * 1024
RETRY = timedelta(days=30)
RETRY_MISSING = timedelta(days=1)
ADD_WAIT = 6  # seconds that adding a source may wait for its icon
# Recognized by content, not by what the site says. SVG is left out: it can carry scripts.
SIGNATURES = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\x00\x00\x01\x00": "image/x-icon",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF8": "image/gif",
}


def image_type(body: bytes) -> str | None:
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for start, kind in SIGNATURES.items() if body.startswith(start)), None)


class _IconLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        rel = (a.get("rel") or "").lower().split()
        if tag == "link" and a.get("href") and ("icon" in rel or "apple-touch-icon" in rel):
            self.links.append(a["href"])


async def find_icon(client: httpx.AsyncClient, site: str) -> tuple[bytes, str] | None:
    links = []
    try:
        page = await fetch(client, site)
        finder = _IconLinks()
        finder.feed(page.body.decode("utf-8", "replace"))
        links = [urljoin(page.url, link) for link in finder.links[:3]]
    except FetchError:
        pass
    for link in [*links, urljoin(site, "/favicon.ico")]:
        try:
            body = (await fetch(client, link, max_bytes=MAX_ICON)).body
        except FetchError:
            continue
        if kind := image_type(body):
            return body, kind
    return None


async def icon_for_new(client: httpx.AsyncClient, site: str) -> tuple[bytes, str] | None:
    """The icon if it comes quickly. If not, the next refresh looks for it again."""
    try:
        async with asyncio.timeout(ADD_WAIT):
            return await find_icon(client, site)
    except TimeoutError:
        return None


async def update_icons(client: httpx.AsyncClient, db: Database) -> bool:
    """Look for the icons that were not looked for lately. True if any was found."""

    def missing() -> list[tuple[int, str]]:
        with db.read() as session:
            checked = Source.icon_checked
            due = or_(
                checked.is_(None),
                checked < now() - RETRY,
                and_(Source.icon.is_(None), checked < now() - RETRY_MISSING),
            )
            sources = session.exec(select(Source).where(Source.enabled, due)).all()
            return [(s.id, s.site_url or s.feed_url) for s in sources]

    def save(source_id: int, found: tuple[bytes, str] | None) -> None:
        with db.write() as session:
            if source := session.get(Source, source_id):
                source.icon_checked = now()
                if found:
                    source.icon, source.icon_type = found

    limit = asyncio.Semaphore(FETCH_CONCURRENCY)

    async def one(source_id: int, site: str) -> bool:
        async with limit:
            found = await find_icon(client, site)
        await asyncio.to_thread(save, source_id, found)
        return found is not None

    return any(await asyncio.gather(*(one(*row) for row in await asyncio.to_thread(missing))))
