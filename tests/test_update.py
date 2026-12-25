import asyncio
import hashlib
import json
import sys
from pathlib import Path

import httpx
import pytest

from app.config import VERSION
from app.core import installer, version
from app.core.installer import InstallError
from app.core.version import RELEASES_API, Release, changelog_url, newer_release, parse_changelog
from app.security.transport import FetchError
from tests.test_app import client, ready, until  # noqa: F401 - fixtures

FILE = b"new version" * 1000
CHANGELOG = """# Changelog

## 9.0.0

- A <b>bold</b> change that
  needs two lines.
- Another one.

## 8.0.0 (2027-01-01)

- An older change.

## 0.0.1

- Known already.
"""


def publish(web, tag="v9.0.0", **asset):
    """Put a release on the fake GitHub, with an installer for the system the tests run on."""
    number = tag.removeprefix("v")
    name = f"HaberOzetleyici-{number}-test.bin"
    asset = {
        "name": name,
        "size": len(FILE),
        "digest": "sha256:" + hashlib.sha256(FILE).hexdigest(),
    } | asset
    web.pages[RELEASES_API] = json.dumps({"tag_name": tag, "assets": [asset]}).encode()
    web.pages[changelog_url(number)] = CHANGELOG.encode()
    url = f"{version.DOWNLOADS}/{tag}/{name}"
    web.pages[url] = httpx.Response(302, headers={"location": "https://files.test/x"})
    web.pages["https://files.test/x"] = lambda _: httpx.Response(200, content=FILE)
    return url


@pytest.fixture(autouse=True)
def system(monkeypatch):
    monkeypatch.setitem(version.FILES, sys.platform, "test.bin")


@pytest.fixture
def installed(monkeypatch):
    """What the installer was given. Here the app counts as installed."""
    calls = []
    monkeypatch.setattr(installer, "problem", lambda: None)
    monkeypatch.setattr(
        installer, "install", lambda file, number: calls.append((file.read_bytes(), number))
    )
    return calls


@pytest.mark.parametrize(
    ("tag", "expected"),
    [("v0.2.0", "0.2.0"), ("v0.10.0", "0.10.0"), ("v0.1.0", None), ("nightly", None)],
)
def test_newer_release(service, web, tag, expected):
    web.pages[RELEASES_API] = json.dumps({"tag_name": tag}).encode()
    found = asyncio.run(newer_release(service.client, "0.1.0"))
    assert (found and found.version) == expected
    assert not found or (found.asset is None and found.notes == [])


def test_no_release_and_odd_answers(service, web):
    for page in (None, b"no json", b"[]", b'{"tag_name": "v9.0.0", "assets": [1]}'):
        web.pages[RELEASES_API] = page
        with pytest.raises(FetchError):
            asyncio.run(newer_release(service.client))


def test_notes_and_file_of_a_release(service, web):
    url = publish(web)
    found = asyncio.run(newer_release(service.client, "0.1.0"))
    assert [n.version for n in found.notes] == ["9.0.0", "8.0.0"]
    assert found.notes[0].items == ["A <b>bold</b> change that needs two lines.", "Another one."]
    assert found.asset.url == url
    publish(web, digest=None)  # without a checksum nothing is installed
    assert asyncio.run(newer_release(service.client, "0.1.0")).asset is None
    assert parse_changelog("- no version\ntext") == []


def test_update_from_the_page(ready, service, web, installed):  # noqa: F811
    publish(web)
    page = ready.post("/update/check").text
    assert "New version: 9.0.0" in page and "Update now" in page
    assert "A &lt;b&gt;bold&lt;/b&gt; change" in page
    closed = []
    service.updater.quit = lambda: closed.append(True)
    ready.post("/update/install")
    until(lambda: closed)
    assert installed == [(FILE, "9.0.0")]
    assert "Installing version 9.0.0" in ready.get("/update/status").text


def _wrong_file(web, url):
    web.pages["https://files.test/x"] = httpx.Response(200, content=b"x" * len(FILE))


def _too_long(web, url):
    web.pages["https://files.test/x"] = httpx.Response(200, content=FILE + b"x")


def _no_https(web, url):
    web.pages["http://files.test/x"] = httpx.Response(200, content=FILE)
    web.pages[url] = httpx.Response(302, headers={"location": "http://files.test/x"})


@pytest.mark.parametrize(
    ("spoil", "code"),
    [
        (_wrong_file, "update_damaged"),
        (_too_long, "update_download"),
        (_no_https, "update_download"),
    ],
)
def test_bad_download_is_not_installed(ready, service, web, installed, spoil, code):  # noqa: F811
    spoil(web, publish(web))
    ready.post("/update/check")
    ready.post("/update/install")
    until(lambda: service.updater.error == code and not service.updater.step)
    page = ready.get("/settings/updates").text
    assert installed == [] and 'role="alert"' in page and "Open the download page" in page
    assert "Update now" in page  # to try again


def test_failed_install_keeps_the_app_open(ready, service, web, installed, monkeypatch):  # noqa: F811
    def fail(file, number):
        raise InstallError("update_failed")

    monkeypatch.setattr(installer, "install", fail)
    service.updater.quit = lambda: pytest.fail("must not quit")
    publish(web)
    ready.post("/update/check")
    ready.post("/update/install")
    until(lambda: service.updater.error == "update_failed" and not service.updater.step)
    assert "You still have the version you had" in ready.get("/update/status").text


def test_source_copy_is_sent_to_the_download_page(ready, service, web):  # noqa: F811
    publish(web)
    page = ready.post("/update/check").text
    assert "runs from source" in page and "Update now" not in page
    ready.post("/update/install")
    assert service.updater.step is None


def test_dot_until_the_changes_are_seen(ready, service):  # noqa: F811
    assert 'class="unseen"' not in ready.get("/").text  # a new user has nothing to catch up on
    service.update_settings(seen_version="0.0.1")
    assert 'class="unseen"' in ready.get("/").text
    assert f"Version {VERSION}" in ready.get("/settings/updates").text
    assert 'class="unseen"' not in ready.get("/").text
    service.updater.release = Release("9.0.0", None, [])
    assert 'class="unseen"' in ready.get("/").text


def test_failed_check_keeps_a_known_release(ready, service, web):  # noqa: F811
    publish(web)
    ready.post("/update/check")
    web.pages.clear()
    page = ready.post("/update/check").text
    assert "Could not ask GitHub" in page and "New version: 9.0.0" in page


def test_place_of_the_mac_app(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")

    def problem(*folders):
        program = tmp_path.joinpath(*folders, "Contents", "MacOS", "HaberOzetleyici")
        program.parent.mkdir(parents=True)
        monkeypatch.setattr(sys, "executable", str(program))
        return installer.problem()

    assert problem("Applications", "News.app") is None
    assert problem("AppTranslocation", "x", "News.app") == "update_location"
    assert problem("dist", "News") == "update_location"


def test_swap_is_undone_when_it_fails(tmp_path):
    target, new, old = (tmp_path / name for name in ("a.app", "new.app", "old.app"))
    target.mkdir()
    with pytest.raises(OSError):
        installer._swap(target, new, old)  # there is no new version
    assert target.exists() and not old.exists()
    new.mkdir()
    Path(new, "file").touch()
    installer._swap(target, new, old)
    assert Path(target, "file").exists() and old.exists()
