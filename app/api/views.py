"""Reads the database into what the templates show."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import exists, func, or_
from sqlmodel import Session, col, select

from app.config import TODAY_LIMIT, TODAY_WINDOW, now
from app.core.queue import Job
from app.core.service import Service
from app.core.textmatch import simplify
from app.core.verify import MISSING
from app.db.models import Article, ArticleTopic, SeenItem, Source, Summary, Topic
from app.security.sanitize import markdown_to_html

COLORS = 6


@dataclass
class Row:
    article: Article
    source: Source
    topics: list[Topic]
    title: str
    text: str  # summary, or the start of the feed text
    state: str  # done, waiting, none, error
    lang: str | None = None
    summary: Summary | None = None

    @property
    def color(self) -> int | None:
        return self.topics[0].color % COLORS if self.topics else None


@dataclass
class Reader:
    row: Row
    detailed: str | None  # safe HTML
    detail_waiting: bool
    detail_partial: str
    other_lang: bool


@dataclass
class Nav:
    topics: list[Topic]
    starred: int
    failing: list[tuple[str, int]] = field(default_factory=list)  # source name, days


def iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds") + "Z"


def local_day(value: datetime) -> date:
    return value.replace(tzinfo=UTC).astimezone().date()


def _shown():
    """An article is listed if it fits a topic, or the user kept it by hand."""
    in_topic = exists().where(ArticleTopic.article_id == Article.id)
    return (Article.status != "hidden") & or_(in_topic, Article.starred, Article.restored)


def _excerpt(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def rows(service: Service, session: Session, articles: list[Article]) -> list[Row]:
    ids = [a.id for a in articles]
    sources = {s.id: s for s in session.exec(select(Source)).all()}
    topics: dict[int, list[Topic]] = {}
    for article_id, topic in session.exec(
        select(ArticleTopic.article_id, Topic)
        .join(Topic, Topic.id == ArticleTopic.topic_id)
        .where(col(ArticleTopic.article_id).in_(ids))
        .order_by(Topic.id)
    ).all():
        topics.setdefault(article_id, []).append(topic)
    settings = service.settings
    summaries: dict[int, Summary] = {}
    for s in session.exec(
        select(Summary).where(col(Summary.article_id).in_(ids), Summary.kind == "short")
    ).all():
        if s.article_id not in summaries or s.lang == settings.summary_lang:
            summaries[s.article_id] = s

    result = []
    for a in articles:
        summary = summaries.get(a.id)
        good = [s["text"] for s in summary.sentences if s["status"] != MISSING] if summary else []
        if summary:
            state = "done"
        elif service.queue.has(Job("short", a.id, settings.summary_lang)):
            state = "waiting"
        else:
            state = "error" if a.summary_error else "none"
        result.append(
            Row(
                article=a,
                source=sources[a.source_id],
                topics=topics.get(a.id, []),
                title=summary.title if summary and settings.translated_titles else a.title,
                text=" ".join(good) or _excerpt(a.rss_text),
                state=state,
                lang=summary.lang if summary else None,
                summary=summary,
            )
        )
    return result


def nav(session: Session) -> Nav:
    failing = [
        (s.name, (now() - s.failing_since).days)
        for s in session.exec(select(Source).where(Source.enabled, Source.error_count >= 2)).all()
        if s.failing_since
    ]
    starred = session.exec(select(func.count()).select_from(Article).where(Article.starred)).one()
    return Nav(list(session.exec(select(Topic).order_by(Topic.id)).all()), starred, failing)


def today(service: Service, session: Session) -> dict:
    since = now() - TODAY_WINDOW
    articles = session.exec(
        select(Article)
        .where(_shown(), Article.published_at >= since)
        .order_by(func.coalesce(Article.importance, 2).desc(), Article.published_at.desc())
        .limit(TODAY_LIMIT)
    ).all()
    scanned = select(func.count()).select_from(SeenItem).where(SeenItem.first_seen >= since)
    items = rows(service, session, list(articles))
    words = sum(len(f"{r.title} {r.text}".split()) for r in items)
    return {
        "rows": items,
        "minutes": max(1, round(words / 180)),
        "scanned": session.exec(scanned).one(),
        "rejected": session.exec(scanned.where(SeenItem.rejected_title.is_not(None))).one(),
    }


def listing(
    service: Service,
    session: Session,
    *,
    topic_id: int | None = None,
    starred: bool = False,
    search: str = "",
    limit: int = 200,
) -> dict:
    query = select(Article).where(_shown())
    if topic_id is not None:
        query = query.where(
            exists().where(ArticleTopic.article_id == Article.id, ArticleTopic.topic_id == topic_id)
        )
    if starred:
        query = query.where(Article.starred).order_by(Article.starred_at.desc())
    query = query.order_by(Article.published_at.desc())
    if search:
        # SQLite cannot fold Turkish letters, so the comparison is made here.
        words = simplify(search).split()
        texts: dict[int, str] = {}
        for s in session.exec(select(Summary)).all():
            texts[s.article_id] = f"{texts.get(s.article_id, '')} {s.title} {s.text}"
        articles = []
        for a in session.exec(query).all():
            text = simplify(f"{a.title} {a.rss_text} {texts.get(a.id, '')}")
            if all(w in text for w in words):
                articles.append(a)
        more = len(articles) > limit
        articles = articles[:limit]
    else:
        articles = list(session.exec(query.limit(limit + 1)).all())
        more = len(articles) > limit
        articles = articles[:limit]

    items = rows(service, session, articles)
    groups: list[tuple[str | None, list[Row]]] = []
    if starred:
        groups = [(None, items)] if items else []
    else:
        for item in items:
            day = local_day(item.article.published_at).isoformat()
            if not groups or groups[-1][0] != day:
                groups.append((day, []))
            groups[-1][1].append(item)
    return {
        "groups": groups,
        "more": more,
        "limit": limit,
        "old": sum(r.state == "none" and r.article.unsummarized for r in items),
    }


def one(service: Service, session: Session, article_id: int) -> Row | None:
    article = session.get(Article, article_id)
    return rows(service, session, [article])[0] if article else None


def reader(service: Service, session: Session, row: Row) -> Reader:
    lang = service.settings.summary_lang
    detailed = {
        s.lang: s
        for s in session.exec(
            select(Summary).where(Summary.article_id == row.article.id, Summary.kind == "detailed")
        ).all()
    }
    chosen = detailed.get(lang) or next(iter(detailed.values()), None)
    job = Job("detailed", row.article.id, lang)
    return Reader(
        row=row,
        detailed=markdown_to_html(chosen.text) if chosen else None,
        detail_waiting=service.queue.has(job),
        detail_partial=service.partial.get(job, ""),
        # The summary was made in another language than the one chosen now.
        other_lang=bool(row.summary and row.summary.lang != lang),
    )


def rejected(session: Session) -> list[tuple[SeenItem, str]]:
    return list(
        session.exec(
            select(SeenItem, Source.name)
            .join(Source, Source.id == SeenItem.source_id)
            .where(SeenItem.rejected_title.is_not(None))
            .order_by(SeenItem.rejected_date.desc())
            .limit(500)
        ).all()
    )
