"""Deletes what is past its storage time. Runs in the background at every start."""

from datetime import timedelta

from sqlalchemy import delete, update
from sqlmodel import Session, col, select

from app.config import FULL_TEXT_KEEP, REJECTED_KEEP, SEEN_KEEP, now
from app.db.models import Article, ArticleTopic, SeenItem, Source, Summary


def delete_articles(session: Session, condition) -> None:
    ids = select(Article.id).where(condition)
    session.execute(delete(Summary).where(col(Summary.article_id).in_(ids)))
    session.execute(delete(ArticleTopic).where(col(ArticleTopic.article_id).in_(ids)))
    session.execute(delete(Article).where(condition))


def clean(session: Session, keep_days: int) -> None:
    moment = now()
    # The clock is the source's own last download, not the calendar: a quiet feed that keeps
    # answering 304, or an app left closed for months, must not make old items new again.
    for source in session.exec(select(Source).where(Source.last_success.is_not(None))).all():
        session.execute(
            delete(SeenItem).where(
                SeenItem.source_id == source.id,
                SeenItem.last_seen < source.last_success - SEEN_KEEP,
            )
        )
    session.execute(
        update(SeenItem)
        .where(SeenItem.first_seen < moment - REJECTED_KEEP)
        .values(rejected_title=None, rejected_url=None, rejected_date=None, reject_reason=None)
    )
    delete_articles(
        session, (~Article.starred) & (Article.created_at < moment - timedelta(days=keep_days))
    )
    session.execute(
        update(Article)
        .where(~Article.starred, Article.created_at < moment - FULL_TEXT_KEEP)
        .values(full_text=None)
    )
