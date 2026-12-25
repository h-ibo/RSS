"""Changes. Article actions answer 204; the window redraws from the "article" event."""

import asyncio
import webbrowser
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.api.pages import STEPS, TABS
from app.api.render import render, service_of
from app.config import VERSION, now
from app.core.fetcher import discover
from app.core.service import Service
from app.core.version import RELEASES_PAGE
from app.db.models import Article, SeenItem, Source
from app.security.transport import FetchError, is_web_url

router = APIRouter()
Text = Annotated[str, Form()]
DONE = 204


def _back(target: str, error: str = "") -> RedirectResponse:
    allowed = {f"/settings/{t}" for t in TABS} | {f"/welcome/{s}" for s in STEPS}
    if target not in allowed:
        target = "/settings/sources"
    return RedirectResponse(f"{target}?error={error}" if error else target, 303)


# --- articles -------------------------------------------------------------------------------


def _change(service: Service, article_id: int, change) -> None:
    with service.db.write() as session:
        article = session.get(Article, article_id)
        if article is None:
            raise HTTPException(404)
        change(article)
    service.call(service.changed, article_id)


@router.post("/article/{article_id}/open", status_code=DONE)
def open_article(
    article_id: int, comments: bool = False, service: Service = Depends(service_of)
) -> None:
    """Open the story, or its comments, in the system browser and mark it as read."""
    with service.db.read() as session:
        article = session.get(Article, article_id)
    url = article and (article.comments_url if comments else article.url)
    if not url or not is_web_url(url):
        raise HTTPException(404)
    webbrowser.open(url)

    def change(article: Article) -> None:
        if article.status == "new":
            article.status = "read"

    if article.status == "new":
        _change(service, article_id, change)


@router.post("/article/{article_id}/read", status_code=DONE)
def toggle_read(article_id: int, service: Service = Depends(service_of)) -> None:
    def change(article: Article) -> None:
        article.status = "new" if article.status == "read" else "read"

    _change(service, article_id, change)


@router.post("/article/{article_id}/star", status_code=DONE)
def toggle_star(article_id: int, service: Service = Depends(service_of)) -> None:
    def change(article: Article) -> None:
        article.starred = not article.starred
        article.starred_at = now() if article.starred else None

    _change(service, article_id, change)


@router.post("/article/{article_id}/hide", status_code=DONE)
def hide(article_id: int, service: Service = Depends(service_of)) -> None:
    def change(article: Article) -> None:
        article.status = "hidden"

    _change(service, article_id, change)
    service.call(service.list_changed)  # the number of headlines changes too


@router.post("/refresh", status_code=DONE)
async def refresh(service: Service = Depends(service_of)) -> None:
    service.spawn(service.refresh())


# --- sources --------------------------------------------------------------------------------


def _refresh_if_ready(service: Service) -> None:
    if service.settings.onboarded:
        service.call(lambda: service.spawn(service.refresh()))


@router.post("/sources")
async def add_source(url: Text, next: Text, service: Service = Depends(service_of)):
    try:
        address, feed = await discover(service.client, url)
    except FetchError as exc:
        return _back(next, exc.code)

    def save() -> None:
        with service.db.write() as session:
            session.add(Source(name=feed.title[:120], feed_url=address, site_url=feed.site_url))

    try:
        await asyncio.to_thread(save)
    except IntegrityError:
        return _back(next, "source_exists")
    service.spawn(service.find_icons())  # the page shows the icon when it comes
    _refresh_if_ready(service)
    return _back(next)


def _source(session, source_id: int) -> Source:
    source = session.get(Source, source_id)
    if source is None:
        raise HTTPException(404)
    return source


@router.post("/sources/{source_id}/toggle")
def toggle_source(source_id: int, next: Text, service: Service = Depends(service_of)):
    with service.db.write() as session:
        source = _source(session, source_id)
        source.enabled = not source.enabled
        enabled = source.enabled
    if enabled:
        _refresh_if_ready(service)
    return _back(next)


@router.post("/sources/{source_id}/rename")
def rename_source(source_id: int, name: Text, next: Text, service: Service = Depends(service_of)):
    if not name.strip():
        return _back(next, "name_missing")
    with service.db.write() as session:
        _source(session, source_id).name = name.strip()[:120]
    return _back(next)


@router.post("/sources/{source_id}/delete")
def delete_source(source_id: int, next: Text, service: Service = Depends(service_of)):
    with service.db.write() as session:
        source = _source(session, source_id)
        session.execute(delete(Article).where(Article.source_id == source_id))
        session.execute(delete(SeenItem).where(SeenItem.source_id == source_id))
        session.delete(source)
    return _back(next)


# --- settings -------------------------------------------------------------------------------


@router.post("/settings/general")
def set_general(
    theme: Annotated[Literal["system", "light", "dark"], Form()],
    keep_days: Annotated[int, Form(ge=1, le=3650)],
    service: Service = Depends(service_of),
):
    service.update_settings(theme=theme, keep_days=keep_days)
    return _back("/settings/general")


@router.post("/settings/theme", status_code=DONE)
def set_theme(
    theme: Annotated[Literal["light", "dark"], Form()], service: Service = Depends(service_of)
) -> None:
    service.update_settings(theme=theme)


@router.post("/update/visit", status_code=DONE)
def visit_update() -> None:
    webbrowser.open(RELEASES_PAGE)


@router.post("/update/check")
async def check_update(service: Service = Depends(service_of)):
    await service.updater.check()
    return render(service, "partials/update.html")


@router.post("/update/install", status_code=DONE)
async def install_update(service: Service = Depends(service_of)) -> None:
    service.spawn(service.updater.install())


@router.post("/welcome/finish")
async def finish(service: Service = Depends(service_of)):
    await asyncio.to_thread(service.update_settings, onboarded=True, seen_version=VERSION)
    service.spawn(service.refresh())
    return RedirectResponse("/", 303)


@router.post("/data/erase")
async def erase(service: Service = Depends(service_of)):
    await asyncio.to_thread(service.db.erase)
    await asyncio.to_thread(service.update_settings)
    return RedirectResponse("/", 303)
