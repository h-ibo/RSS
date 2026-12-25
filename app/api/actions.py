"""Changes. Article actions answer 204; the window redraws from the "article" event."""

import asyncio
import webbrowser
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import func, select

from app.api import views
from app.api.pages import STEPS, TABS, reader_response
from app.api.render import render, service_of
from app.config import VERSION, now
from app.core.fetcher import discover, rematch, restore
from app.core.icons import icon_for_new
from app.core.queue import NEW, STARRED
from app.core.retention import delete_articles
from app.core.service import MODEL_SIZES, Service
from app.core.textmatch import parse_keywords
from app.core.version import RELEASES_PAGE
from app.db.models import Article, SeenItem, Source, Topic
from app.llm.providers import API_PROVIDERS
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


def _change(service: Service, article_id: int, change) -> Article:
    with service.db.write() as session:
        article = session.get(Article, article_id)
        if article is None:
            raise HTTPException(404)
        change(article)
    service.call(service.changed, article_id)
    return article


@router.post("/article/{article_id}/open")
def open_article(article_id: int, service: Service = Depends(service_of)):
    def change(article: Article) -> None:
        if article.status == "new":
            article.status = "read"

    _change(service, article_id, change)
    return reader_response(service, article_id, "short")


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

    article = _change(service, article_id, change)
    if article.starred:
        service.request("detailed", article, STARRED)


@router.post("/article/{article_id}/hide", status_code=DONE)
def hide(article_id: int, service: Service = Depends(service_of)) -> None:
    def change(article: Article) -> None:
        article.status = "hidden"

    _change(service, article_id, change)


def _clear_error(article: Article) -> None:
    article.summary_error = None


@router.post("/article/{article_id}/summarize", status_code=DONE)
def summarize(article_id: int, service: Service = Depends(service_of)) -> None:
    article = _change(service, article_id, _clear_error)
    service.request("short", article)
    service.call(service.changed, article_id)


@router.post("/article/{article_id}/detail")
async def detail(article_id: int, service: Service = Depends(service_of)):
    def prepare():
        with service.db.read() as session:
            row = views.one(service, session, article_id)
            if row is None:
                raise HTTPException(404)
            return row.article, views.reader(service, session, row).detailed

    article, existing = await asyncio.to_thread(prepare)
    if not existing:
        await asyncio.to_thread(_change, service, article_id, _clear_error)
        service.request("detailed", article)
        await asyncio.sleep(0)  # let the job enter the queue before the page is drawn
    return await asyncio.to_thread(reader_response, service, article_id, "detail")


@router.post("/article/{article_id}/visit", status_code=DONE)
def visit(article_id: int, comments: bool = False, service: Service = Depends(service_of)) -> None:
    """Open the original in the system browser."""
    with service.db.read() as session:
        article = session.get(Article, article_id)
    url = article and (article.comments_url if comments else article.url)
    if not url or not is_web_url(url):
        raise HTTPException(404)
    webbrowser.open(url)


@router.post("/summarize-old", status_code=DONE)
def summarize_old(service: Service = Depends(service_of)) -> None:
    with service.db.read() as session:
        found = views.listing(service, session, limit=5000)
        waiting = [
            r.article
            for _, items in found["groups"]
            for r in items
            if r.state == "none" and r.article.unsummarized
        ]
    for article in waiting:
        service.request("short", article, NEW)
    service.call(service.broker.publish, "list")


@router.post("/rejected/{source_id}/{key}/restore", status_code=DONE)
def restore_item(source_id: int, key: str, service: Service = Depends(service_of)) -> None:
    try:
        raw = bytes.fromhex(key)
    except ValueError:
        raise HTTPException(404) from None
    with service.db.write() as session:
        article = restore(session, source_id, raw)
    if article is None:
        raise HTTPException(404)
    if not article.unsummarized:
        service.request("short", article, NEW)
    service.call(service.broker.publish, "list")


@router.post("/rejected/{source_id}/{key}/visit", status_code=DONE)
def visit_rejected(source_id: int, key: str, service: Service = Depends(service_of)) -> None:
    try:
        raw = bytes.fromhex(key)
    except ValueError:
        raise HTTPException(404) from None
    with service.db.read() as session:
        item = session.get(SeenItem, (source_id, raw))
    if item is None or not item.rejected_url or not is_web_url(item.rejected_url):
        raise HTTPException(404)
    webbrowser.open(item.rejected_url)


@router.post("/refresh", status_code=DONE)
async def refresh(service: Service = Depends(service_of)) -> None:
    service.spawn(service.refresh())


# --- sources and topics ---------------------------------------------------------------------


def _refresh_if_ready(service: Service) -> None:
    if service.settings.onboarded:
        service.call(lambda: service.spawn(service.refresh()))


@router.post("/sources")
async def add_source(url: Text, next: Text, service: Service = Depends(service_of)):
    try:
        address, feed = await discover(service.client, url)
    except FetchError as exc:
        return _back(next, exc.code)

    icon = await icon_for_new(service.client, feed.site_url or address)

    def save() -> None:
        source = Source(name=feed.title[:120], feed_url=address, site_url=feed.site_url)
        if icon:
            source.icon, source.icon_type = icon
            source.icon_checked = now()
        with service.db.write() as session:
            session.add(source)

    try:
        await asyncio.to_thread(save)
    except IntegrityError:
        return _back(next, "source_exists")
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
        delete_articles(session, Article.source_id == source_id)
        session.execute(delete(SeenItem).where(SeenItem.source_id == source_id))
        session.delete(source)
    return _back(next)


@router.post("/topics")
def add_topic(
    name: Text,
    keywords: Text,
    next: Text,
    excluded: Text = "",
    service: Service = Depends(service_of),
):
    return _save_topic(service, None, name, keywords, excluded, next)


@router.post("/topics/{topic_id}")
def edit_topic(
    topic_id: int,
    name: Text,
    keywords: Text,
    next: Text,
    excluded: Text = "",
    service: Service = Depends(service_of),
):
    return _save_topic(service, topic_id, name, keywords, excluded, next)


def _save_topic(service, topic_id, name, keywords, excluded, next):
    words = parse_keywords(keywords)
    if not name.strip():
        return _back(next, "name_missing")
    if not words:
        return _back(next, "keywords_missing")
    with service.db.write() as session:
        if topic_id is None:
            count = session.exec(select(func.count()).select_from(Topic)).one()
            topic = Topic(name="", color=count % views.COLORS)
        else:
            topic = session.get(Topic, topic_id)
            if topic is None:
                raise HTTPException(404)
        topic.name = name.strip()[:80]
        topic.keywords = words
        topic.excluded = parse_keywords(excluded)
        session.add(topic)
        session.flush()
        rematch(session, list(session.exec(select(Topic)).all()))
    _refresh_if_ready(service)
    return _back(next)


@router.post("/topics/{topic_id}/delete")
def delete_topic(topic_id: int, next: Text, service: Service = Depends(service_of)):
    with service.db.write() as session:
        topic = session.get(Topic, topic_id)
        if topic is None:
            raise HTTPException(404)
        others = session.exec(select(Topic).where(Topic.id != topic_id)).all()
        rematch(session, list(others))
        session.flush()
        session.delete(topic)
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


@router.post("/settings/ai")
def set_ai(
    model: Text = "",
    ollama_url: Text = "",
    light_mode: Annotated[bool, Form()] = False,
    pause_on_battery: Annotated[bool, Form()] = False,
    translated_titles: Annotated[bool, Form()] = False,
    service: Service = Depends(service_of),
):
    values: dict[str, object] = {
        "light_mode": light_mode,
        "translated_titles": translated_titles,
    }
    if service.local:  # the form shows these fields only for Ollama
        if not model.strip():
            return _back("/settings/ai", "model_missing")
        if not is_web_url(ollama_url.strip()):
            return _back("/settings/ai", "bad_url")
        values |= {
            "model": model.strip(),
            "ollama_url": ollama_url.strip().rstrip("/"),
            "pause_on_battery": pause_on_battery,
        }
    service.update_settings(**values)
    return _back("/settings/ai")


def _use(service: Service, **values: object) -> None:
    service.update_settings(**values)
    service.queue.problem = None
    if service.settings.onboarded:
        service.call(lambda: service.spawn(service.enqueue()))


@router.post("/ai/provider")
def set_provider(
    provider: Annotated[Literal["ollama", "anthropic", "openai", "gemini"], Form()],
    next: Text,
    service: Service = Depends(service_of),
):
    if provider != "ollama":
        service.keys.load(provider)
    _use(service, provider=provider)
    return _back(next)


@router.post("/ai/key")
def set_key(model: Text, next: Text, key: Text = "", service: Service = Depends(service_of)):
    """An empty key field keeps the stored key."""
    provider = service.settings.provider
    if service.local or not model.strip():
        return _back(next, "model_missing")
    stored = service.keys.save(provider, key.strip()) if key.strip() else True
    if not service.keys.load(provider):
        return _back(next, "key_missing")
    models = service.settings.api_models | {provider: model.strip()}
    _use(service, api_models=models)
    return _back(next, "" if stored else "key_not_stored")


@router.post("/ai/key/delete")
def delete_key(next: Text, service: Service = Depends(service_of)):
    if not service.local:
        service.keys.delete(service.settings.provider)
    return _back(next)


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


@router.post("/ai/pull")
async def pull(model: Text, service: Service = Depends(service_of)):
    if model not in MODEL_SIZES:
        raise HTTPException(400)
    error = service.start_pull(model)
    return render(
        service, "partials/ai_status.html", ai=await service.model_status(), error=error or ""
    )


@router.post("/ai/model")
async def use_model(model: Text, service: Service = Depends(service_of)):
    """Switch to a model that Ollama already has."""
    await asyncio.to_thread(service.update_settings, model=model.strip())
    return render(service, "partials/ai_status.html", ai=await service.model_status(), error="")


@router.post("/ai/test")
async def test_model(service: Service = Depends(service_of)):
    return render(service, "partials/ai_test.html", result=await service.speed_test())


@router.post("/ai/light", status_code=DONE)
def use_light_mode(service: Service = Depends(service_of)) -> None:
    service.update_settings(light_mode=True)


@router.post("/welcome/finish")
async def finish(service: Service = Depends(service_of)):
    await asyncio.to_thread(service.update_settings, onboarded=True, seen_version=VERSION)
    service.spawn(service.refresh())
    return RedirectResponse("/", 303)


@router.post("/data/erase")
async def erase(service: Service = Depends(service_of)):
    service.queue.clear()
    for provider in API_PROVIDERS:
        await asyncio.to_thread(service.keys.delete, provider)
    await asyncio.to_thread(service.db.erase)
    await asyncio.to_thread(service.update_settings)
    return RedirectResponse("/", 303)
