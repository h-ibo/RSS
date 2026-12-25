import asyncio
import sqlite3

import httpx
import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlmodel import SQLModel, select

from app.api import views
from app.config import ROOT, VERSION, now
from app.core.icons import find_icon, image_type
from app.core.version import own_changelog
from app.db.models import Article, SeenItem, Source
from app.db.settings import load_settings
from app.db.writer import MIGRATIONS, Database
from tests.conftest import FIXTURES

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def test_icon_from_page_then_favicon(service, web):
    web.pages["https://a.test/"] = b"<html><head><link rel='icon' href='/i.svg'></head></html>"
    web.pages["https://a.test/i.svg"] = b"<svg onload='x()'/>"
    web.pages["https://a.test/favicon.ico"] = httpx.Response(200, content=PNG)
    assert asyncio.run(find_icon(service.client, "https://a.test/")) == (PNG, "image/png")
    assert asyncio.run(find_icon(service.client, "https://b.test/")) is None
    assert image_type(b"<html>") is None


def test_version_is_the_same_everywhere():
    assert f'version = "{VERSION}"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert own_changelog()[0].version == VERSION and own_changelog()[0].items


def check_upgraded(path):
    """The columns are those of a new database, and the news is still there."""
    db = Database(path)
    for name, table in SQLModel.metadata.tables.items():
        columns = {c["name"] for c in inspect(db.engine).get_columns(name)}
        assert columns == set(table.columns.keys())
    assert set(inspect(db.engine).get_table_names()) == set(SQLModel.metadata.tables)
    assert load_settings(db).onboarded
    with db.read() as session:
        assert session.exec(select(Source)).one().name == "Old"
        assert len(session.exec(select(SeenItem)).all()) == 3
        groups = views.listing(session)["groups"]
        assert {r.article.title for _, rows in groups for r in rows} == {
            "Chrome fix",
            "Weather report",  # version 0.1 had filtered it out
        }
        ((_, starred),) = views.listing(session, starred=True)["groups"]
        assert starred[0].article.title == "Chrome fix" and starred[0].article.status == "read"
    with db.write() as session:
        session.add(
            Article(source_id=1, seen_key=b"n" * 16, url="u", title="New", published_at=now())
        )
    db.engine.dispose()


def old_database(path) -> sqlite3.Connection:
    raw = sqlite3.connect(path)
    raw.executescript((FIXTURES / "database_v2.sql").read_text(encoding="utf-8"))
    return raw


def test_database_of_0_1_1_is_upgraded(tmp_path):
    path = tmp_path / "old.sqlite3"
    old_database(path).close()
    check_upgraded(path)
    Database(path).engine.dispose()  # opens again without another upgrade


def test_database_from_the_first_version_is_upgraded(tmp_path):
    path = tmp_path / "old.sqlite3"
    raw = old_database(path)
    for column in ("icon", "icon_type", "icon_checked"):
        raw.execute(f"ALTER TABLE source DROP COLUMN {column}")
    raw.execute("PRAGMA user_version=1")
    raw.commit()
    raw.close()
    check_upgraded(path)


def test_failed_upgrade_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite3"
    raw = old_database(path)
    before = list(raw.iterdump())
    monkeypatch.setitem(MIGRATIONS, 2, [*MIGRATIONS[2], "DROP TABLE nothing"])
    with pytest.raises(OperationalError):
        Database(path)
    assert list(raw.iterdump()) == before
    assert raw.execute("PRAGMA user_version").fetchone() == (2,)
    raw.close()
