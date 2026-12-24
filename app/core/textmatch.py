"""Keyword matching that treats Turkish and English letters the same way."""

import re
import unicodedata
from functools import lru_cache


def simplify(text: str) -> str:
    """Lower case without accents; ı, İ and I all become i."""
    text = text.replace("ı", "i").replace("İ", "i")
    split = unicodedata.normalize("NFKD", text)
    return "".join(c for c in split if not unicodedata.combining(c)).casefold()


@lru_cache(maxsize=2048)
def pattern(keyword: str) -> re.Pattern[str]:
    """Match from the start of a word. Quoted or short (up to 3 letters): the whole word."""
    quoted = len(keyword) > 2 and keyword[0] == keyword[-1] == '"'
    word = keyword.strip('"').strip()
    end = r"(?!\w)" if quoted or len(word) <= 3 else ""
    return re.compile(rf"(?<!\w){re.escape(simplify(word))}{end}")


def find(keywords: list[str], simplified: str) -> str | None:
    """The first keyword found in text that already went through simplify()."""
    return next((k for k in keywords if pattern(k).search(simplified)), None)


def parse_keywords(raw: str) -> list[str]:
    """Split a comma or line separated list; drop blanks and repeats."""
    words = (" ".join(w.split()) for w in re.split(r"[,\n]", raw))
    return list(dict.fromkeys(w for w in words if w.strip('" ')))
