"""Replaces the installed app with a downloaded version and starts it again.

A file that the app downloads itself carries no "came from the internet" mark, so the system does
not repeat the warning of the first start. The caller has already compared the checksum.
"""

import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Waits until this process ($1) has ended, removes the old version ($3) and opens the app ($2).
RESTART = """
n=0
while kill -0 "$1" 2>/dev/null; do
  n=$((n + 1))
  if [ "$n" -gt 100 ]; then kill -9 "$1"; fi
  sleep 0.2
done
rm -rf "$3"
exec /usr/bin/open "$2"
"""


class InstallError(Exception):
    """`code` is the end of a text key (error.<code>)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _bundle() -> Path:
    return Path(sys.executable).parents[2]  # X.app/Contents/MacOS/HaberOzetleyici


def problem() -> str | None:
    """Why this copy of the app cannot replace itself, as an error code."""
    if not getattr(sys, "frozen", False) or sys.platform not in ("darwin", "win32"):
        return "update_source"
    if sys.platform == "darwin":
        app = _bundle()
        # macOS runs a downloaded app that was never moved from a read-only copy.
        if (
            app.suffix != ".app"
            or "AppTranslocation" in app.parts
            or not os.access(app.parent, os.W_OK)
        ):
            return "update_location"
    return None


def install(file: Path, version: str) -> None:
    """Prepare the new version. It starts as soon as this process ends, so quit right after."""
    if code := problem():
        raise InstallError(code)
    try:
        if sys.platform == "darwin":
            _install_mac(file, version, _bundle())
        else:
            _install_windows(file)
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException) as exc:
        raise InstallError("update_failed", str(exc)) from exc


def _environment() -> dict[str, str]:
    # Without this the new version would take itself for a child process of the old one.
    return os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}


def _run(*command: str | Path) -> None:
    subprocess.run(command, check=True, capture_output=True, timeout=180)  # noqa: S603


def _install_mac(image: Path, version: str, target: Path) -> None:
    # Next to the app, so that swapping the two is only a rename.
    work = Path(tempfile.mkdtemp(prefix=".haber-update-", dir=target.parent))
    new, old = work / "new.app", work / "old.app"
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as mount:
            attach = ("attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount)
            _run("/usr/bin/hdiutil", *attach, image)
            try:
                app = next(Path(mount).glob("*.app"), None)
                if app is None:
                    raise InstallError("update_damaged", "no app in the disk image")
                _run("/usr/bin/ditto", app, new)
            finally:
                _run("/usr/bin/hdiutil", "detach", "-force", mount)
        _run("/usr/bin/codesign", "--verify", "--deep", "--strict", new)
        info = plistlib.loads((new / "Contents" / "Info.plist").read_bytes())
        if info.get("CFBundleShortVersionString") != version:
            raise InstallError("update_damaged", "unexpected version")
        _swap(target, new, old)
    except BaseException:
        if target.exists():  # otherwise the only copy of the app is in there
            shutil.rmtree(work, ignore_errors=True)
        raise
    subprocess.Popen(  # noqa: S603
        ["/bin/sh", "-c", RESTART, "sh", str(os.getpid()), str(target), str(work)],
        env=_environment(),
        cwd="/",
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _swap(target: Path, new: Path, old: Path) -> None:
    target.rename(old)
    try:
        new.rename(target)
    except OSError:
        old.rename(target)
        raise


def _install_windows(setup: Path) -> None:
    # setup.iss waits for this process and opens the app when it is done.
    subprocess.Popen(  # noqa: S603
        [str(setup), "/SILENT", "/SP-", "/NORESTART", f"/WAITPID={os.getpid()}"],
        env=_environment(),
        cwd=setup.parent,  # not the folder of the app, which would then be in use
    )
