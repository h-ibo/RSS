"""Looks for new versions of the app and installs them when the user asks for it."""

import asyncio
import logging
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from app.core import installer
from app.core.events import Broker
from app.core.version import Asset, Release, newer_release
from app.security.transport import FetchError, download

log = logging.getLogger(__name__)
CHECK_EVERY = 6 * 60 * 60  # seconds


class Updater:
    def __init__(self, client: httpx.AsyncClient, broker: Broker, folder: Path) -> None:
        self.client = client
        self.broker = broker
        self.folder = folder  # for the download; emptied at every start
        self.release: Release | None = None  # newer than this version
        self.checked = False
        self.error: str | None = None
        self.step: str | None = None  # "download" or "install"
        self.done = 0
        self.quit: Callable[[], None] = lambda: None  # set by app.main

    @property
    def blocked(self) -> str | None:
        """Why the update has to be downloaded by hand, if it does."""
        if self.release and not self.release.asset:
            return "update_no_file"
        return installer.problem()

    async def watch(self) -> None:
        await asyncio.to_thread(shutil.rmtree, self.folder, ignore_errors=True)
        while True:
            await self.check()
            await asyncio.sleep(CHECK_EVERY)

    async def check(self) -> None:
        if self.step:
            return
        try:
            release = await newer_release(self.client)
        except FetchError as exc:
            log.info("No answer about new versions: %s", exc)
            error = "update_check"
        else:
            self.release, error = release, None
        self.checked = True
        if not self.step:  # an update may have been started in the meantime
            self.error = error
            self.broker.publish("update")

    async def install(self) -> None:
        """Download, check and install, then quit. The new version opens by itself."""
        if self.step or not self.release or self.blocked:
            return
        version, asset = self.release.version, self.release.asset
        self.step, self.done, self.error = "download", 0, None
        self.broker.publish("update")
        try:
            file = await self._download(asset)
            self.step = "install"
            self.broker.publish("update")
            await asyncio.to_thread(installer.install, file, version)
        except FetchError as exc:
            log.warning("Update not downloaded: %s", exc)
            self.error = "update_download"
        except installer.InstallError as exc:
            log.warning("Update not installed: %s", exc)
            self.error = exc.code
        except OSError as exc:
            log.warning("Update not installed: %s", exc)
            self.error = "update_failed"
        else:
            log.info("Version %s is installed, restarting", version)
            self.quit()
            return
        self.step = None
        self.broker.publish("update")

    async def _download(self, asset: Asset) -> Path:
        await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
        file = self.folder / asset.name
        last = 0.0

        def progress(done: int) -> None:
            nonlocal last
            self.done = done
            if time.monotonic() - last > 0.2:
                last = time.monotonic()
                self.broker.publish("update_progress", done=done, total=asset.size)

        if await download(self.client, asset.url, file, asset.size, progress) != asset.sha256:
            raise installer.InstallError("update_damaged", "wrong checksum")
        return file
