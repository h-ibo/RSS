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


_COMMON = frozenset(
    "a an and are as at be been by for from has have in is it its of on or that the this to was "
    "were which will with".split()
)


def is_english(text: str) -> bool:
    """False if the text is clearly in another language. A few words cannot tell."""
    words = re.findall(r"\w+", text.lower())
    return len(words) < 8 or sum(w in _COMMON for w in words) / len(words) >= 0.1


def parse_keywords(raw: str) -> list[str]:
    """Split a comma or line separated list; drop blanks and repeats."""
    words = (" ".join(w.split()) for w in re.split(r"[,\n]", raw))
    return list(dict.fromkeys(w for w in words if w.strip('" ')))
