"""Tables. An item's identity (SeenItem) outlives its content (Article)."""

from pydantic import NaiveDatetime
from sqlalchemy import Column, LargeBinary, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.config import now


class Source(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    feed_url: str = Field(unique=True)
    site_url: str = ""
    enabled: bool = True
    added_at: NaiveDatetime = Field(default_factory=now)
    last_attempt: NaiveDatetime | None = None
    last_success: NaiveDatetime | None = None  # last 200 answer; the 90-day clock runs on this
    etag: str | None = None
    last_modified: str | None = None
    error_count: int = 0
    last_error: str | None = None
    failing_since: NaiveDatetime | None = None
    icon: bytes | None = None
    icon_type: str | None = None
    icon_checked: NaiveDatetime | None = None


class SeenItem(SQLModel, table=True):
    source_id: int = Field(foreign_key="source.id", primary_key=True)
    key: bytes = Field(sa_column=Column(LargeBinary(16), primary_key=True))
    first_seen: NaiveDatetime = Field(index=True)
    last_seen: NaiveDatetime


class Article(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("source_id", "seen_key"),)

    id: int | None = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="source.id", index=True)
    seen_key: bytes = Field(sa_column=Column(LargeBinary(16), nullable=False))
    guid: str | None = None
    url: str
    comments_url: str | None = None
    title: str
    published_at: NaiveDatetime = Field(index=True)
    date_estimated: bool = False
    created_at: NaiveDatetime = Field(default_factory=now)
    status: str = "new"  # new, read, hidden
    starred: bool = False
    starred_at: NaiveDatetime | None = None


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str  # JSON
