"""Jinja2 setup and the values that every page needs."""

from functools import partial

from fastapi import Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.api import views
from app.config import APP_NAME, VERSION, WEB_DIR
from app.core.service import Service
from app.i18n import LANGS, t
from app.llm.providers import API_PROVIDERS

env = Environment(
    loader=FileSystemLoader(WEB_DIR / "templates"),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
env.filters["iso"] = views.iso


def service_of(request: Request) -> Service:
    return request.app.state.service


def render(service: Service, template: str, **values: object) -> HTMLResponse:
    settings = service.settings
    html = env.get_template(template).render(
        t=partial(t, settings.ui_lang),
        lang=settings.ui_lang,
        langs=LANGS,
        settings=settings,
        app_name=APP_NAME,
        version=VERSION,
        update=service.update,
        providers=API_PROVIDERS,
        **values,
    )
    return HTMLResponse(html)


def page(service: Service, template: str, view: str, **values: object) -> HTMLResponse:
    """A page with the sidebar and the top bar."""
    version = service.broker.version
    with service.db.read() as session:
        nav = views.nav(session)
    values = {"search": "", "topic": None} | values
    return render(
        service,
        template,
        view=view,
        nav=nav,
        list_version=version,
        progress=service.progress(),
        **values,
    )
