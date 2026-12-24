"""What the app needs from a text model, whichever provider runs it."""

from collections.abc import AsyncIterator
from functools import cache
from typing import Protocol

from app.config import PROMPTS_DIR
from app.llm.schemas import ShortSummary

# 8,192 tokens of context minus instructions and answer; Turkish runs near 2.5 characters a token.
MAX_INPUT_CHARS = 12_000


class LLMUnavailable(Exception):
    """The provider cannot be reached or the model is missing. Waiting jobs stop too."""


class LLMBadOutput(Exception):
    """The model answered, but not in the requested form."""


class Summarizer(Protocol):
    model: str

    async def short_summary(self, sentences: list[str], lang: str) -> ShortSummary: ...

    def detailed(self, text: str, lang: str) -> AsyncIterator[str]: ...


@cache
def prompt(lang: str, name: str) -> str:
    return (PROMPTS_DIR / lang / f"{name}.txt").read_text(encoding="utf-8")


def as_data(text: str) -> str:
    """Mark article text as data; it cannot close the section it stands in."""
    safe = text.replace("<article", "< article").replace("</article", "< /article")
    return f"<article>\n{safe}\n</article>"


def number_sentences(sentences: list[str], limit: int = MAX_INPUT_CHARS) -> str:
    """The opening sentences that fit; news puts the main facts first."""
    lines: list[str] = []
    size = 0
    for number, sentence in enumerate(sentences, start=1):
        line = f"[{number}] {sentence[:2000]}"
        size += len(line) + 1
        if size > limit:
            break
        lines.append(line)
    return "\n".join(lines)


def split_text(text: str, limit: int = MAX_INPUT_CHARS) -> list[str]:
    """Split at paragraph ends; a single longer paragraph is cut."""
    chunks: list[str] = []
    current = ""
    for paragraph in text.split("\n"):
        pieces = [paragraph[i : i + limit] for i in range(0, len(paragraph), limit)] or [""]
        for piece in pieces:
            if current and len(current) + len(piece) + 1 > limit:
                chunks.append(current)
                current = piece
            else:
                current = f"{current}\n{piece}" if current else piece
    if current.strip():
        chunks.append(current)
    return chunks
