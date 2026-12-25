"""Pages. Everything here that touches the database is a plain def, run in a worker thread."""

import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from sqlmodel import select

from app.api import views
from app.api.render import page, render, service_of
from app.config import VERSION, now
from app.core.service import Service
from app.core.version import own_changelog
from app.db.models import Source, Topic

router = APIRouter()
TABS = ("sources", "topics", "ai", "general", "updates", "about")
STEPS = ("hello", "ai", "sources", "topics")


def _error(code: str) -> str:
    return code if re.fullmatch(r"[a-z_]{1,30}", code) else ""


@router.get("/")
def today(service: Service = Depends(service_of)):
    if not service.settings.onboarded:
        return RedirectResponse("/welcome/hello", 303)
    with service.db.read() as session:
        data = views.today(service, session)
    return page(service, "today.html", "today", **data)


@router.get("/stream")
def stream(limit: int = 200, service: Service = Depends(service_of)):
    with service.db.read() as session:
        data = views.listing(service, session, limit=max(1, min(limit, 5000)))
    return page(service, "list.html", "stream", **data)


@router.get("/starred")
def starred(limit: int = 200, service: Service = Depends(service_of)):
    with service.db.read() as session:
        data = views.listing(service, session, starred=True, limit=max(1, min(limit, 5000)))
    return page(service, "list.html", "starred", **data)


@router.get("/topic/{topic_id}")
def topic(topic_id: int, limit: int = 200, service: Service = Depends(service_of)):
    with service.db.read() as session:
        found = session.get(Topic, topic_id)
        if found is None:
            raise HTTPException(404)
        data = views.listing(service, session, topic_id=topic_id, limit=max(1, min(limit, 5000)))
    return page(service, "list.html", "topic", topic=found, **data)


@router.get("/search")
def search(q: str = "", limit: int = 200, service: Service = Depends(service_of)):
    q = q.strip()[:200]
    if not q:
        return RedirectResponse("/stream", 303)
    with service.db.read() as session:
        data = views.listing(service, session, search=q, limit=max(1, min(limit, 5000)))
    return page(service, "list.html", "search", search=q, **data)


@router.get("/rejected")
def rejected(service: Service = Depends(service_of)):
    with service.db.read() as session:
        items = views.rejected(session)
    return page(service, "rejected.html", "rejected", items=items)


@router.get("/article/{article_id}/row")
def row(article_id: int, service: Service = Depends(service_of)):
    with service.db.read() as session:
        found = views.one(service, session, article_id)
    if found is None or found.article.status == "hidden":
        return render(service, "partials/nothing.html")
    return render(service, "partials/row.html", row=found)


def reader_response(service: Service, article_id: int, tab: str):
    with service.db.read() as session:
        found = views.one(service, session, article_id)
        if found is None:
            raise HTTPException(404)
        data = views.reader(service, session, found)
    return render(
        service,
        "partials/reader.html",
        reader=data,
        row=found,
        tab=tab,
        problem=service.queue.problem,
    )


@router.get("/article/{article_id}/reader")
def reader(article_id: int, tab: str = "short", service: Service = Depends(service_of)):
    return reader_response(service, article_id, tab)


def _setup_lists(service: Service) -> dict:
    settings = service.settings
    current_month = settings.tokens_month == f"{now():%Y-%m}"
    with service.db.read() as session:
        return {
            "has_key": not service.local and bool(service.keys.load(settings.provider)),
            "api_model": "" if service.local else service.api_model(settings.provider),
            "tokens": settings.tokens_used if current_month else 0,
            "sources": list(session.exec(select(Source).order_by(Source.id)).all()),
            "topics": list(session.exec(select(Topic).order_by(Topic.id)).all()),
        }


@router.get("/settings/{tab}")
def settings(tab: str, error: str = "", service: Service = Depends(service_of)):
    if tab not in TABS:
        raise HTTPException(404)
    if tab == "updates" and service.settings.seen_version != VERSION:
        service.update_settings(seen_version=VERSION)
    return render(
        service,
        "settings.html",
        tab=tab,
        tabs=TABS,
        error=_error(error),
        next=f"/settings/{tab}",
        data_path=service.db.path,
        changes=own_changelog() if tab == "updates" else [],
        **_setup_lists(service),
    )


@router.get("/welcome/{step}")
def welcome(step: str, error: str = "", service: Service = Depends(service_of)):
    if step not in STEPS:
        raise HTTPException(404)
    number = STEPS.index(step)
    return render(
        service,
        "welcome.html",
        step=step,
        number=number,
        steps=STEPS,
        error=_error(error),
        next=f"/welcome/{step}",
        **_setup_lists(service),
    )


@router.get("/update/status")
def update_status(service: Service = Depends(service_of)):
    return render(service, "partials/update.html")


@router.get("/ai/status")
async def ai_status(service: Service = Depends(service_of)):
    return render(service, "partials/ai_status.html", ai=await service.model_status(), error="")


@router.get("/events")
async def events(service: Service = Depends(service_of)):
    async def stream():
        async for message in service.broker.stream():
            yield message
            if message.startswith("event: hello"):
                service.publish_progress()

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.get("/sources/{source_id}/icon")
def icon(source_id: int, service: Service = Depends(service_of)):
    with service.db.read() as session:
        source = session.get(Source, source_id)
    if source is None or not source.icon:
        raise HTTPException(404)
    headers = {"Cache-Control": "private, max-age=86400"}
    return Response(source.icon, media_type=source.icon_type, headers=headers)
