"""Reads the database into what the templates show."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from sqlalchemy import func, or_
from sqlmodel import Session, col, select

from app.config import now
from app.core.textmatch import simplify
from app.db.models import Article, Source


@dataclass
class Row:
    article: Article
    source: Source


@dataclass
class Nav:
    sources: list[tuple[Source, int]]  # with the number of today's headlines
    starred: int
    failing: list[tuple[str, int]]  # source name, days


def iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds") + "Z"


def local_day(value: datetime) -> date:
    return value.replace(tzinfo=UTC).astimezone().date()


def day_start() -> datetime:
    """The last midnight on the user's clock, in UTC like the dates in the database."""
    midnight = datetime.combine(datetime.now().astimezone().date(), time.min)
    return midnight.astimezone(UTC).replace(tzinfo=None)


def _shown():
    """Needs a join with Source. A source that is turned off keeps only its starred stories."""
    return (Article.status != "hidden") & or_(col(Source.enabled), Article.starred)


def _query():
    return select(Article, Source).join(Source, Source.id == Article.source_id).where(_shown())


def _rows(found) -> list[Row]:
    return [Row(article, source) for article, source in found]


def nav(session: Session) -> Nav:
    counts = dict(
        session.exec(
            select(Article.source_id, func.count())
            .where(Article.status != "hidden", Article.published_at >= day_start())
            .group_by(Article.source_id)
        ).all()
    )
    enabled = session.exec(select(Source).where(Source.enabled).order_by(Source.id)).all()
    starred = select(func.count()).where(Article.starred, Article.status != "hidden")
    return Nav(
        sources=[(s, counts.get(s.id, 0)) for s in enabled],
        starred=session.exec(starred).one(),
        failing=[
            (s.name, (now() - s.failing_since).days)
            for s in enabled
            if s.error_count >= 2 and s.failing_since
        ],
    )


def today(session: Session, source: Source | None = None) -> dict:
    """Every headline of today, newest first; of one source if it is given."""
    query = _query().where(Article.published_at >= day_start())
    if source:
        query = query.where(Article.source_id == source.id)
    return {"rows": _rows(session.exec(query.order_by(Article.published_at.desc())).all())}


def listing(session: Session, *, starred: bool = False, search: str = "", limit: int = 200) -> dict:
    query = _query()
    if starred:
        query = query.where(Article.starred).order_by(Article.starred_at.desc())
    query = query.order_by(Article.published_at.desc())
    if search:
        # SQLite cannot fold Turkish letters, so the comparison is made here.
        words = simplify(search).split()
        items = [
            row
            for row in _rows(session.exec(query).all())
            if all(word in simplify(f"{row.article.title} {row.source.name}") for word in words)
        ]
    else:
        items = _rows(session.exec(query.limit(limit + 1)).all())
    more = len(items) > limit
    items = items[:limit]

    groups: list[tuple[str | None, list[Row]]] = []
    if starred:
        groups = [(None, items)] if items else []
    else:
        for item in items:
            day = local_day(item.article.published_at).isoformat()
            if not groups or groups[-1][0] != day:
                groups.append((day, []))
            groups[-1][1].append(item)
    return {"groups": groups, "more": more, "limit": limit}


def one(session: Session, article_id: int) -> Row | None:
    article = session.get(Article, article_id)
    return Row(article, session.get(Source, article.source_id)) if article else None
