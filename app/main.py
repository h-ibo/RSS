"""Starts the local server and opens the window."""

import argparse
import logging
import socket
import threading
import time
import webbrowser

import uvicorn

from app.api.server import create_app
from app.config import APP_NAME, data_dir
from app.core.service import Service
from app.db.writer import Database
from app.security.transport import safe_client


class Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        """The window, not the server thread, decides when the app ends."""


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument(
        "--browser", action="store_true", help="use the default browser instead of a window"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it would log every address

    service = Service(Database(data_dir() / "haber.sqlite3"), safe_client())
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    server = Server(
        uvicorn.Config(
            create_app(service),
            access_log=False,
            log_level="warning",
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
        if args.browser:
            webbrowser.open(url)
            print("Ctrl+C to quit")
            thread.join()
        else:
            import webview

            webview.create_window(APP_NAME, url, width=1200, height=780, min_size=(760, 520))
            webview.start()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
