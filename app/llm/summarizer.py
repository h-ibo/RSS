"""What the app needs from a text model, whichever provider runs it."""

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from functools import cache

from pydantic import ValidationError

from app.config import PROMPTS_DIR
from app.core.textmatch import wrong_language
from app.llm.schemas import ShortSummary

# 8,192 tokens of context minus instructions and answer; Turkish runs near 2.5 characters a token.
MAX_INPUT_CHARS = 12_000


REMINDER = {
    "tr": "Başlığı ve özeti Türkçe yaz.",
    "en": "Write the title and the summary in English.",
}
WRONG_LANGUAGE = {
    "tr": "Önceki yanıtın Türkçe değildi. Bütün cümleleri Türkçeye çevirerek yeniden yaz.",
    "en": "Your previous answer was not in English. Write every sentence again in English.",
}


class LLMUnavailable(Exception):
    """The provider cannot be used now. Waiting background jobs stop too.

    `code` is a stable name that the interface translates (error.<code>).
    """

    def __init__(self, code: str = "llm_unavailable", detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class LLMBadOutput(Exception):
    """The model answered, but not in the requested form."""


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


class Summarizer(ABC):
    """A provider only has to say how one request is sent; the rest is shared."""

    model: str
    parallel = 1  # requests at the same time
    schema: dict = ShortSummary.model_json_schema()
    tokens = 0  # used by this object so far, where the provider bills them

    @abstractmethod
    def _chat(self, system: str, user: str, schema: dict | None = None) -> AsyncIterator[str]:
        """Stream the answer. With a schema the answer is JSON that follows it."""

    async def short_summary(self, sentences: list[str], lang: str) -> ShortSummary:
        system = prompt(lang, "short") + "\n" + json.dumps(self.schema)
        user = as_data(number_sentences(sentences)) + "\n\n" + REMINDER[lang]
        error: ValidationError | None = None
        result: ShortSummary | None = None
        for _ in range(2):
            answer = "".join([part async for part in self._chat(system, user, self.schema)])
            try:
                result = ShortSummary.model_validate_json(answer)
            except ValidationError as exc:
                error = exc
                continue
            if not wrong_language(" ".join(s.text for s in result.summary), lang):
                return result
            user += "\n" + WRONG_LANGUAGE[lang]  # small models often keep the article's language
        if result:  # in the wrong language it is still a summary
            return result
        raise LLMBadOutput("short_summary") from error

    async def detailed(self, text: str, lang: str) -> AsyncIterator[str]:
        chunks = split_text(text)
        while len(chunks) > 1:  # too long for one request: summarize parts, then join them
            notes = []
            for chunk in chunks:
                parts = self._chat(prompt(lang, "notes"), as_data(chunk))
                notes.append("".join([p async for p in parts]))
            shorter = split_text("\n\n".join(notes))
            chunks = shorter if len(shorter) < len(chunks) else shorter[:1]
        async for part in self._chat(prompt(lang, "detailed"), as_data(chunks[0])):
            yield part
