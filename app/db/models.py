"""Tables. An item's identity (SeenItem) outlives its content (Article)."""

from pydantic import NaiveDatetime
from sqlalchemy import JSON, Column, LargeBinary, UniqueConstraint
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
    # Filled for 7 days when the filter dropped the item, for the "Filtered out" view.
    rejected_title: str | None = None
    rejected_url: str | None = None
    rejected_date: NaiveDatetime | None = None
    reject_reason: str | None = None  # "no_topic" or "excluded:<word>"


class Topic(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    keywords: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    excluded: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    color: int = 0
    # v0.2: matching by meaning
    description: str = ""
    examples: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    embedding: bytes | None = None
    embedding_model: str | None = None
    threshold: float | None = None


class Article(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("source_id", "seen_key"),)

    id: int | None = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="source.id", index=True)
    seen_key: bytes = Field(sa_column=Column(LargeBinary(16), nullable=False))
    guid: str | None = None
    url: str
    comments_url: str | None = None
    title: str
    rss_text: str = ""
    full_text: str | None = None
    published_at: NaiveDatetime = Field(index=True)
    date_estimated: bool = False
    created_at: NaiveDatetime = Field(default_factory=now)
    importance: int | None = None
    status: str = "new"  # new, read, hidden
    starred: bool = False
    starred_at: NaiveDatetime | None = None
    unsummarized: bool = False  # older than 48 hours on arrival: only on request
    restored: bool = False  # brought back by hand from the filtered items
    preview_only: bool = False  # the page could not be read, the feed text was used
    summary_error: str | None = None
    # v0.2
    embedding: bytes | None = None
    embedding_model: str | None = None
    cluster_id: int | None = None


class ArticleTopic(SQLModel, table=True):
    article_id: int = Field(foreign_key="article.id", primary_key=True)
    topic_id: int = Field(foreign_key="topic.id", primary_key=True, index=True)
    match_type: str = "keyword"
    match_value: str = ""
    score: float | None = None


class Summary(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("article_id", "kind", "lang"),)

    id: int | None = Field(default=None, primary_key=True)
    article_id: int = Field(foreign_key="article.id", index=True)
    kind: str  # short, detailed
    lang: str
    title: str = ""
    text: str
    # short only: [{"text", "status", "quote"}]; the quote survives the 7-day full text limit
    sentences: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    model: str
    created_at: NaiveDatetime = Field(default_factory=now)


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str  # JSON
