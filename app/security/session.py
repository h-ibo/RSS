"""Protection of the local server: one-time code, session cookie, Origin check, CSP."""

import hmac
import secrets
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse, RedirectResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COOKIE = "haber_session"
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


class SessionGate:
    def __init__(self) -> None:
        self._token = secrets.token_urlsafe(32)
        self._code: str | None = None

    def new_code(self) -> str:
        self._code = secrets.token_urlsafe(32)
        return self._code

    def redeem(self, code: str) -> str | None:
        """Return the session token once for a valid code, then forget the code."""
        if self._code and hmac.compare_digest(code.encode(), self._code.encode()):
            self._code = None
            return self._token
        return None

    def valid(self, token: str) -> bool:
        return hmac.compare_digest(token.encode(), self._token.encode())


def _cookie(header: str) -> str:
    try:
        morsel = SimpleCookie(header).get(COOKIE)
    except CookieError:
        return ""
    return morsel.value if morsel else ""


class SecurityMiddleware:
    """Plain ASGI, so that Server-Sent Events are not buffered."""

    def __init__(self, app: ASGIApp, gate: SessionGate) -> None:
        self.app = app
        self.gate = gate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None  # there are no websockets

        async def guarded_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CSP
                headers["X-Content-Type-Options"] = "nosniff"
                # "no-referrer" would turn the Origin of our own form posts into "null".
                headers["Referrer-Policy"] = "same-origin"
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if origin is not None and origin != f"http://{headers.get('host', '')}":
            return await PlainTextResponse("Forbidden", 403)(scope, receive, guarded_send)

        if scope["path"] == "/" and scope["method"] == "GET":
            code = parse_qs(scope["query_string"].decode("latin-1")).get("t", [""])[0]
            token = self.gate.redeem(code) if code else None
            if token:
                response = RedirectResponse("/", 303)
                response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")
                return await response(scope, receive, guarded_send)

        if not self.gate.valid(_cookie(headers.get("cookie", ""))):
            return await PlainTextResponse("Unauthorized", 401)(scope, receive, guarded_send)
        return await self.app(scope, receive, guarded_send)
