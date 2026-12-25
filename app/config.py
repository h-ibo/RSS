"""Fixed limits and paths. User-changeable values live in the Setting table."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "Haber Özetleyici"
APP_DIR_NAME = "HaberOzetleyici"
VERSION = "0.1.1"
REPOSITORY = "h-ibo/RSS"

ROOT = Path(__file__).resolve().parent.parent
LOCALES_DIR = ROOT / "locales"
PROMPTS_DIR = ROOT / "prompts"
WEB_DIR = ROOT / "app" / "web"

MAX_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT = 15.0
DISCOVER_TIMEOUT = 20.0  # finding the feed of a new source, all attempts together
CONNECT_TIMEOUT = 3.0  # for one address of a host that has more of them
MAX_REDIRECTS = 3
FETCH_CONCURRENCY = 8

FRESH_WINDOW = timedelta(hours=48)
FUTURE_TOLERANCE = timedelta(hours=24)
MIN_RSS_CHARS = 400

SEEN_KEEP = timedelta(days=90)
REJECTED_KEEP = timedelta(days=7)
FULL_TEXT_KEEP = timedelta(days=7)

TODAY_WINDOW = timedelta(hours=24)
TODAY_LIMIT = 7


def data_dir() -> Path:
    override = os.environ.get("HABER_DATA_DIR")
    path = Path(override) if override else Path(user_data_dir(APP_DIR_NAME, appauthor=False))
    path.mkdir(parents=True, exist_ok=True)
    return path


def now() -> datetime:
    """Current UTC time without tzinfo, which is how every date is stored in SQLite."""
    return datetime.now(UTC).replace(tzinfo=None)
