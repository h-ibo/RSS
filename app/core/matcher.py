"""Decides which topics an item belongs to. v0.1: keywords only."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.core.textmatch import find, simplify
from app.db.models import Topic


@dataclass
class Match:
    topics: dict[int, str] = field(default_factory=dict)  # topic id: matching keyword
    reason: str | None = None  # why nothing matched


def match(title: str, description: str, topics: Iterable[Topic]) -> Match:
    """An excluded word keeps the item out of that topic whatever else matches."""
    text = simplify(f"{title}\n{description}")
    result = Match()
    excluded = None
    for topic in topics:
        keyword = find(topic.keywords, text)
        if keyword is None:
            continue
        if word := find(topic.excluded, text):
            excluded = word
        else:
            result.topics[topic.id] = keyword
    if not result.topics:
        result.reason = f"excluded:{excluded}" if excluded else "no_topic"
    return result
