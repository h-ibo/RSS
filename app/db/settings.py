"""User settings, stored as JSON values."""

import json

from pydantic import BaseModel
from sqlmodel import select

from app.db.models import Setting
from app.db.writer import Database


class Settings(BaseModel):
    theme: str = "system"  # system, light, dark
    onboarded: bool = False
    keep_days: int = 30
    last_refresh: str | None = None
    seen_version: str = ""  # whose changes the user has seen


def load_settings(db: Database) -> Settings:
    with db.read() as session:
        stored = {row.key: json.loads(row.value) for row in session.exec(select(Setting))}
    return Settings(**stored)


def save_settings(db: Database, **values: object) -> None:
    with db.write() as session:
        for key, value in values.items():
            if key not in Settings.model_fields:
                raise KeyError(key)
            session.merge(Setting(key=key, value=json.dumps(value)))
