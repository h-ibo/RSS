"""Asks GitHub whether there is a newer release, and reads what changed in each version."""

import json
import re
import sys
from dataclasses import dataclass, field

import httpx

from app.config import APP_DIR_NAME, REPOSITORY, ROOT, VERSION
from app.security.transport import FetchError, fetch

RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download"
FILES = {"darwin": "macos-arm64.dmg", "win32": "windows-x64.exe"}


@dataclass
class Notes:
    version: str
    items: list[str] = field(default_factory=list)


@dataclass
class Asset:
    """The installer for this system."""

    name: str
    url: str
    size: int
    sha256: str


@dataclass
class Release:
    version: str
    asset: Asset | None
    notes: list[Notes]  # of every version newer than this one, newest first


def changelog_url(version: str) -> str:
    return f"https://raw.githubusercontent.com/{REPOSITORY}/v{version}/CHANGELOG.md"


def _numbers(version: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version, re.ASCII)
    return tuple(map(int, match.groups())) if match else None


def parse_changelog(text: str) -> list[Notes]:
    """The bullet points under each "## 1.2.3" heading of CHANGELOG.md."""
    found: list[Notes] = []
    for line in text.splitlines():
        if heading := re.match(r"## (\d+\.\d+\.\d+)\b", line):
            found.append(Notes(heading[1]))
        elif found and line.startswith("- "):
            found[-1].items.append(line[2:].strip())
        elif found and found[-1].items and line.startswith("  "):
            found[-1].items[-1] += " " + line.strip()
    return found


def own_changelog() -> list[Notes]:
    return parse_changelog((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))


def _asset(release: dict, version: str) -> Asset | None:
    """None when the release has no file for this system or GitHub gives no checksum for it."""
    name = f"{APP_DIR_NAME}-{version}-{FILES.get(sys.platform)}"
    for item in release.get("assets", []):
        digest = str(item.get("digest"))
        if item["name"] == name and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            # The address is built here, so that an answer cannot point to another place.
            url = f"{DOWNLOADS}/v{version}/{name}"
            return Asset(name, url, int(item["size"]), digest.removeprefix("sha256:"))
    return None


async def newer_release(client: httpx.AsyncClient, current: str = VERSION) -> Release | None:
    """The latest release if it is newer than `current`. Raises FetchError."""
    page = await fetch(client, RELEASES_API, {"Accept": "application/vnd.github+json"})
    try:
        data = json.loads(page.body)
        version = str(data["tag_name"]).removeprefix("v")
        latest, mine = _numbers(version), _numbers(current)
        if not latest or not mine or latest <= mine:
            return None
        asset = _asset(data, version)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FetchError("bad_answer") from exc
    try:
        changes = await fetch(client, changelog_url(version))
        notes = parse_changelog(changes.body.decode("utf-8", "replace"))
    except FetchError:
        notes = []  # an update without a description is still an update
    return Release(version, asset, [n for n in notes if mine < _numbers(n.version) <= latest])
