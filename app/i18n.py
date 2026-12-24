"""Interface texts come from locales/en.json; no visible text is written in code."""

import json
from functools import cache

from app.config import LOCALES_DIR

LANG = "en"  # of the interface and of the summaries


@cache
def _table() -> dict[str, str]:
    return json.loads((LOCALES_DIR / f"{LANG}.json").read_text(encoding="utf-8"))


def t(key: str, **values: object) -> str:
    """The text for `key`. With n=1 the "<key>.one" variant is used when there is one."""
    table = _table()
    if values.get("n") == 1 and f"{key}.one" in table:
        key = f"{key}.one"
    text = table.get(key, key)
    return text.format(**values) if values else text
