"""Interface texts come from locales/<lang>.json; no visible text is written in code."""

import ctypes
import json
import locale
import os
import subprocess
import sys
from functools import cache

from app.config import LOCALES_DIR

LANGS = ("tr", "en")


@cache
def _table(lang: str) -> dict[str, str]:
    return json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def t(lang: str, key: str, **values: object) -> str:
    """Translate `key`. With n=1 the "<key>.one" variant is used when there is one."""
    table = _table(lang if lang in LANGS else "en")
    if values.get("n") == 1 and f"{key}.one" in table:
        key = f"{key}.one"
    text = table.get(key, key)
    return text.format(**values) if values else text


def system_lang() -> str:
    """Turkish if the operating system runs in Turkish, English otherwise."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(  # noqa: S603 - fixed command
                ["/usr/bin/defaults", "read", "-g", "AppleLanguages"],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout
            name = out.replace("(", "").strip().strip('"')
        elif sys.platform == "win32":
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            name = locale.windows_locale.get(lcid, "")
        else:
            name = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    except (OSError, subprocess.SubprocessError):
        name = ""
    return "tr" if name.lower().startswith("tr") else "en"
