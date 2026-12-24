"""Opens the database. Every write goes through Database.write(), one at a time."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, event, text
from sqlmodel import Session, SQLModel, create_engine

from app.db import models  # noqa: F401 - registers the tables

SCHEMA_VERSION = 2
# MIGRATIONS[n] holds the statements that take the database from version n to n + 1.
MIGRATIONS: dict[int, list[str]] = {
    1: [
        "ALTER TABLE source ADD COLUMN icon BLOB",
        "ALTER TABLE source ADD COLUMN icon_type VARCHAR",
        "ALTER TABLE source ADD COLUMN icon_checked DATETIME",
    ],
}


def _pragmas(connection, _record) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine: Engine = create_engine(
            f"sqlite:///{path}", connect_args={"check_same_thread": False}
        )
        event.listen(self.engine, "connect", _pragmas)
        self._lock = threading.Lock()
        self._migrate()

    def _migrate(self) -> None:
        with self.engine.begin() as connection:
            version = connection.execute(text("PRAGMA user_version")).scalar_one()
            if version > SCHEMA_VERSION:
                raise RuntimeError("The database was made by a newer version of the app.")
            if version == 0:
                SQLModel.metadata.create_all(connection)
            else:
                for step in range(version, SCHEMA_VERSION):
                    for statement in MIGRATIONS[step]:
                        connection.execute(text(statement))
            connection.execute(text(f"PRAGMA user_version={SCHEMA_VERSION}"))

    @contextmanager
    def read(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as session:
            yield session

    @contextmanager
    def write(self) -> Iterator[Session]:
        """Commits on success, rolls back on an error."""
        with self._lock, Session(self.engine, expire_on_commit=False) as session:
            yield session
            session.commit()

    def erase(self) -> None:
        """Empty every table and give the space back ("Delete all data")."""
        with self.write() as session:
            for table in reversed(SQLModel.metadata.sorted_tables):
                session.execute(table.delete())
        with self._lock, self.engine.connect() as connection:
            raw = connection.execution_options(isolation_level="AUTOCOMMIT")
            raw.execute(text("VACUUM"))
            raw.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
