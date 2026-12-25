"""Starts the local server and opens the window."""

import argparse
import logging
import os
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx
import uvicorn

from app.api.server import create_app
from app.config import APP_NAME, VERSION, data_dir
from app.core import installer
from app.core.service import Service
from app.db.writer import Database
from app.llm.anthropic import AnthropicSummarizer
from app.llm.summarizer import prompt
from app.security.transport import safe_client


class Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        """The window, not the server thread, decides when the app ends."""


log = logging.getLogger(__name__)


def set_up_log() -> None:
    """The packaged app has no terminal, so it writes to a file in the data folder."""
    if getattr(sys, "frozen", False):
        path = data_dir() / "haber.log"
        handler = RotatingFileHandler(path, maxBytes=500_000, backupCount=1, encoding="utf-8")
    else:
        handler = logging.StreamHandler()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[handler],
    )
    for name in ("httpx", "httpx2", "anthropic", "uvicorn", "trafilatura"):
        logging.getLogger(name).setLevel(logging.WARNING)  # httpx would log every address


def self_test(url: str) -> None:
    """Used by CI on the packaged app, where a missing file shows only when it is needed."""
    import keyring
    import trafilatura

    with httpx.Client(follow_redirects=True, trust_env=False) as client:
        page = client.get(url)
        page.raise_for_status()
        if page.url.path != "/welcome/hello":
            raise SystemExit(f"unexpected page: {page.url.path}")
        base = str(page.url.join("/"))
        for path in ("static/app.js", "static/vendor/htmx.min.js", "settings/ai", "ai/status"):
            client.get(base + path).raise_for_status()
    text = trafilatura.extract("<html><body><article><p>" + "Test text. " * 40 + "</p></article>")
    if not text:
        raise SystemExit("article extraction does not work")
    prompt("short")
    AnthropicSummarizer("key", "model")._client()
    if sys.platform != "linux":
        import webview  # noqa: F401

        if "fail" in type(keyring.get_keyring()).__module__:
            raise SystemExit("no system key store")


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument(
        "--browser", action="store_true", help="use the default browser instead of a window"
    )
    parser.add_argument(
        "--self-test", action="store_true", help="check that the packaged parts load, then exit"
    )
    parser.add_argument(
        "--install-update", type=Path, metavar="FILE", help="used by CI: install FILE and restart"
    )
    args = parser.parse_args()
    if args.install_update:
        installer.install(args.install_update.resolve(), VERSION)
        return
    if args.self_test:
        os.environ["HABER_DATA_DIR"] = tempfile.mkdtemp()
    set_up_log()

    service = Service(Database(data_dir() / "haber.sqlite3"), safe_client())
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    server = Server(
        uvicorn.Config(
            create_app(service),
            access_log=False,
            log_config=None,
            timeout_graceful_shutdown=1,  # an open event stream must not hold up closing
        )
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit("The local server could not start.")
        time.sleep(0.02)

    url = f"http://127.0.0.1:{listener.getsockname()[1]}/?t={service.gate.new_code()}"
    try:
        if args.self_test:
            self_test(url)
        elif args.browser:
            service.updater.quit = lambda: setattr(server, "should_exit", True)
            webbrowser.open(url)
            print("Ctrl+C to quit")
            thread.join()
        else:
            import webview

            window = webview.create_window(
                APP_NAME, url, width=1200, height=780, min_size=(760, 520)
            )
            service.updater.quit = window.destroy
            window.events.loaded += lambda: log.info("Window loaded")  # CI looks for this line
            webview.start()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
