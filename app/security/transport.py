"""HTTP client for untrusted addresses (feeds and articles).

The address check sits in the network backend, at the point where the TCP connection is made.
The name is resolved once, every answer must be a public address, and the connection goes to the
very address that was checked, so a DNS answer cannot change in between (DNS rebinding). The URL
keeps its host name, so TLS certificates are verified as usual.
"""

import asyncio
import hashlib
import ipaddress
import re
import socket
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpcore
import httpx

from app.config import CONNECT_TIMEOUT, FETCH_TIMEOUT, MAX_BYTES, MAX_REDIRECTS

USER_AGENT = "HaberOzetleyici/0.1 (RSS reader)"
Resolver = Callable[[str, int], Awaitable[list[str]]]


class FetchError(Exception):
    """`code` is a stable name that the interface translates (error.<code>)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class BlockedAddress(httpcore.ConnectError):
    pass


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96"):
            return False  # tunnels that can carry a private IPv4 address
    return ip.is_global and not ip.is_multicast


async def resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


class GuardedBackend(httpcore.AsyncNetworkBackend):
    def __init__(
        self, resolver: Resolver = resolve, inner: httpcore.AsyncNetworkBackend | None = None
    ) -> None:
        self._resolve = resolver
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's signature
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            addresses = await self._resolve(host, port)
        except OSError as exc:
            raise httpcore.ConnectError(str(exc)) from exc
        if not addresses or not all(is_public(a) for a in addresses):
            raise BlockedAddress(host)
        error: Exception | None = None
        for number, address in enumerate(addresses, start=1):
            # Without this limit a network with broken IPv6 uses up all the time on the first one.
            limit = timeout
            if number < len(addresses):
                limit = min(timeout or CONNECT_TIMEOUT, CONNECT_TIMEOUT)
            try:
                return await self._inner.connect_tcp(
                    address, port, limit, local_address, socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
        raise error or httpcore.ConnectError(host)

    async def connect_unix_socket(self, *args: object, **kwargs: object):
        raise BlockedAddress("unix socket")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _Stream(httpx.AsyncByteStream):
    def __init__(self, response: httpcore.Response) -> None:
        self._response = response

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for part in self._response.aiter_stream():
            yield part

    async def aclose(self) -> None:
        await self._response.aclose()


class SafeTransport(httpx.AsyncBaseTransport):
    def __init__(self, backend: httpcore.AsyncNetworkBackend | None = None) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=20,
            network_backend=backend or GuardedBackend(),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        response = await self._pool.handle_async_request(
            httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=url.raw_scheme, host=url.raw_host, port=url.port, target=url.raw_path
                ),
                headers=request.headers.raw,
                content=request.stream,
                extensions=request.extensions,
            )
        )
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_Stream(response),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


def safe_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    # trust_env=False: a proxy from the environment would bypass the address check.
    return httpx.AsyncClient(
        transport=transport or SafeTransport(),
        timeout=FETCH_TIMEOUT,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": USER_AGENT},
    )


@dataclass
class Fetched:
    status: int
    url: str
    headers: httpx.Headers
    body: bytes


def is_web_url(url: str) -> bool:
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.host)


BOT_CHECK = re.compile(
    rb"<title>\s*(are we human|just a moment|attention required|are you a robot)", re.IGNORECASE
)


def is_bot_check(headers: httpx.Headers, body: bytes = b"") -> bool:
    """True for a "prove that you are human" page that a site sent instead of its content."""
    if headers.get("cf-mitigated") == "challenge":
        return True
    # These pages are short. The limit keeps out an article that has such a title.
    return len(body) < 30_000 and bool(BOT_CHECK.search(body))


@contextmanager
def _fetch_errors() -> Iterator[None]:
    try:
        yield
    except BlockedAddress as exc:
        raise FetchError("blocked_address") from exc
    except (TimeoutError, httpx.TimeoutException, httpcore.TimeoutException) as exc:
        raise FetchError("timeout") from exc
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        httpcore.NetworkError,
        httpcore.ProtocolError,
        OSError,
    ) as exc:
        raise FetchError("network", type(exc).__name__) from exc


async def fetch(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str] | None = None,
    max_bytes: int = MAX_BYTES,
) -> Fetched:
    """GET with size, time and redirect limits. Every redirect is checked again."""
    with _fetch_errors():
        async with asyncio.timeout(FETCH_TIMEOUT):
            for _ in range(MAX_REDIRECTS + 1):
                if not is_web_url(url):
                    raise FetchError("bad_url")
                async with client.stream("GET", url, headers=headers) as response:
                    if response.has_redirect_location:
                        url = str(response.url.join(response.headers["location"]))
                        continue
                    if response.status_code == 304:
                        return Fetched(304, url, response.headers, b"")
                    if is_bot_check(response.headers):
                        raise FetchError("bot_check")
                    if response.status_code >= 400:
                        raise FetchError("http_status", str(response.status_code))
                    body = bytearray()
                    async for part in response.aiter_bytes():
                        body += part
                        if len(body) > max_bytes:
                            raise FetchError("too_big")
                    if is_bot_check(response.headers, bytes(body)):
                        raise FetchError("bot_check")
                    return Fetched(response.status_code, url, response.headers, bytes(body))
            raise FetchError("redirects")


async def download(
    client: httpx.AsyncClient, url: str, file: Path, size: int, progress: Callable[[int], None]
) -> str:
    """Save a file of a known size, over HTTPS only. Returns its SHA-256 checksum."""
    with _fetch_errors():
        for _ in range(MAX_REDIRECTS + 1):
            if not is_web_url(url) or httpx.URL(url).scheme != "https":
                raise FetchError("bad_url")
            async with client.stream("GET", url) as response:
                if response.has_redirect_location:
                    url = str(response.url.join(response.headers["location"]))
                    continue
                if response.status_code != 200:
                    raise FetchError("http_status", str(response.status_code))
                checksum, done = hashlib.sha256(), 0
                with file.open("wb") as out:  # noqa: ASYNC230 - small writes to a local disk
                    async for part in response.aiter_bytes():
                        done += len(part)
                        if done > size:
                            raise FetchError("too_big")
                        out.write(part)
                        checksum.update(part)
                        progress(done)
                return checksum.hexdigest()
        raise FetchError("redirects")
