"""User settings, stored as JSON values."""

import json

from pydantic import BaseModel
from sqlmodel import select

from app.db.models import Setting
from app.db.writer import Database
from app.i18n import system_lang

STANDARD_MODEL = "llama3.1:8b"
LIGHT_MODEL = "llama3.2:3b"


class Settings(BaseModel):
    ui_lang: str = "en"
    summary_lang: str = "en"
    theme: str = "system"  # system, light, dark
    onboarded: bool = False
    provider: str = "ollama"  # or a key of API_PROVIDERS
    api_models: dict[str, str] = {}  # provider: model, where it is not the default
    model: str = STANDARD_MODEL  # the Ollama model
    ollama_url: str = "http://127.0.0.1:11434"
    light_mode: bool = False
    pause_on_battery: bool = True
    translated_titles: bool = True
    keep_days: int = 30
    last_refresh: str | None = None
    tokens_month: str = ""  # "2026-12"
    tokens_used: int = 0  # by API providers in that month


def load_settings(db: Database) -> Settings:
    with db.read() as session:
        stored = {row.key: json.loads(row.value) for row in session.exec(select(Setting))}
    lang = system_lang()
    return Settings(**({"ui_lang": lang, "summary_lang": lang} | stored))


def save_settings(db: Database, **values: object) -> None:
    with db.write() as session:
        for key, value in values.items():
            if key not in Settings.model_fields:
                raise KeyError(key)
            session.merge(Setting(key=key, value=json.dumps(value)))
