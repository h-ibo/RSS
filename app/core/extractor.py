"""Article text from a web page, without menus, ads and comments."""

import asyncio

import httpx
import trafilatura

from app.security.transport import FetchError, fetch

MAX_TEXT = 60_000


async def article_text(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    """Return (text, final address). The text is empty when the page gives nothing useful."""
    page = await fetch(client, url)
    kind = page.headers.get("content-type", "text/html").lower()
    if "html" not in kind:
        raise FetchError("not_html")
    text = await asyncio.to_thread(
        trafilatura.extract, page.body, include_comments=False, include_tables=False
    )
    return (text or "")[:MAX_TEXT], page.url
