"""Asks GitHub whether there is a newer release. Nothing is downloaded or installed."""

import json
import re

import httpx

from app.config import REPOSITORY, VERSION
from app.security.transport import FetchError, fetch

RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"


def _numbers(version: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, match.groups())) if match else None


async def newer_version(client: httpx.AsyncClient, current: str = VERSION) -> str | None:
    try:
        page = await fetch(client, RELEASES_API, {"Accept": "application/vnd.github+json"})
        tag = str(json.loads(page.body)["tag_name"])
    except (FetchError, ValueError, KeyError, TypeError):
        return None  # offline, no release yet, or an unexpected answer
    latest, mine = _numbers(tag), _numbers(current)
    return tag.removeprefix("v") if latest and mine and latest > mine else None
