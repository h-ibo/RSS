import asyncio

import httpcore
import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.server import create_app
from app.config import CONNECT_TIMEOUT, FETCH_TIMEOUT
from app.core.fetcher import parse_feed
from app.security.transport import (
    FetchError,
    GuardedBackend,
    SafeTransport,
    fetch,
    is_public,
    safe_client,
)
from tests.conftest import FIXTURES

BASE = "http://127.0.0.1"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.1", "192.168.1.1", "172.16.0.1", "169.254.169.254", "0.0.0.0",
        "100.64.0.1", "224.0.0.1", "::1", "fe80::1%eth0", "fc00::1", "::ffff:192.168.1.1",
        "64:ff9b::c0a8:101", "2002:c0a8:0101::1",
    ],
)  # fmt: skip
def test_private_addresses_are_not_public(address):
    assert not is_public(address)


def test_public_addresses():
    assert is_public("93.184.216.34")
    assert is_public("2606:2800:220:1::1")


class RecordingBackend(httpcore.AsyncNetworkBackend):
    """Stands in for the network: records where a connection goes and answers it."""

    def __init__(self, answer: bytes):
        self.connected: list[str] = []
        self.answer = answer

    async def connect_tcp(self, host, port, *args, **kwargs):
        self.connected.append(host)
        return httpcore.AsyncMockStream([self.answer])


def guarded(names: dict[str, list[list[str]]], answer=b"HTTP/1.1 200 OK\r\n\r\nhello"):
    """names[host] lists the answers of successive DNS lookups."""

    async def resolver(host, port):
        answers = names[host]
        return answers.pop(0) if len(answers) > 1 else answers[0]

    network = RecordingBackend(answer)
    return safe_client(SafeTransport(GuardedBackend(resolver, network))), network


def get(client, url, **kwargs):
    async def run():
        async with client:
            return await fetch(client, url, **kwargs)

    return asyncio.run(run())


def test_connection_goes_to_the_address_that_was_checked():
    # A second lookup would give the router: the checked answer must be the one used.
    client, network = guarded({"news.test": [["93.184.216.34"], ["192.168.1.1"]]})
    assert get(client, "http://news.test/").body == b"hello"
    assert network.connected == ["93.184.216.34"]


@pytest.mark.parametrize("answer", [["192.168.1.1"], ["93.184.216.34", "127.0.0.1"], []])
def test_private_address_is_never_connected(answer):
    client, network = guarded({"evil.test": [answer]})
    with pytest.raises(FetchError) as error:
        get(client, "http://evil.test/")
    assert error.value.code == "blocked_address"
    assert network.connected == []


def test_redirect_to_the_local_network_is_blocked():
    reply = b"HTTP/1.1 302 Found\r\nLocation: http://router.test/\r\nContent-Length: 0\r\n\r\n"
    client, network = guarded(
        {"news.test": [["93.184.216.34"]], "router.test": [["192.168.1.1"]]}, reply
    )
    with pytest.raises(FetchError) as error:
        get(client, "http://news.test/")
    assert error.value.code == "blocked_address"
    assert network.connected == ["93.184.216.34"]


@pytest.mark.parametrize(
    ("page", "code"),
    [
        (httpx.Response(302, headers={"location": "file:///etc/passwd"}), "bad_url"),
        (httpx.Response(302, headers={"location": "/again"}), "redirects"),
        (httpx.Response(200, content=b"x" * 2000), "too_big"),
        (httpx.Response(500), "http_status"),
        (httpx.Response(200, content=b"<html><title>Are we human?</title>"), "bot_check"),
        (httpx.Response(403, headers={"cf-mitigated": "challenge"}), "bot_check"),
    ],
)
def test_fetch_limits(page, code):
    client = safe_client(httpx.MockTransport(lambda request: page))
    with pytest.raises(FetchError) as error:
        get(client, "https://news.test/", max_bytes=1000)
    assert error.value.code == code


def test_billion_laughs_does_not_expand():
    try:
        feed = parse_feed((FIXTURES / "billion_laughs.xml").read_bytes(), "https://x.test/")
    except FetchError:
        return
    assert all(len(e.title) + len(e.rss_text) < 10_000 for e in feed.entries)


def test_external_entity_is_not_read(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    body = (
        f'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x SYSTEM "{secret.as_uri()}">]>'
        '<rss version="2.0"><channel><title>T</title><item><title>a &x;</title>'
        "<link>https://x.test/1</link><description>&x;</description></item></channel></rss>"
    )
    try:
        feed = parse_feed(body.encode(), "https://x.test/")
    except FetchError:
        return
    assert "TOP-SECRET" not in repr(feed)


@pytest.fixture
def app(service):
    return create_app(service)


def test_one_time_code_and_session(app, service):
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        assert client.get("/stream").status_code == 401
        assert client.get("/events").status_code == 401
        assert client.get("/?t=wrong").status_code == 401
        code = service.gate.new_code()
        response = client.get(f"/?t={code}")
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/stream").status_code == 200
        client.cookies.clear()
        assert client.get(f"/?t={code}").status_code == 401  # the code works once


def test_foreign_host_and_origin_are_refused(app, service):
    with TestClient(app, base_url=BASE) as client:
        client.get(f"/?t={service.gate.new_code()}")
        assert client.get("/stream", headers={"host": "evil.test"}).status_code == 400
        for origin in ("http://evil.test", "null", "http://127.0.0.1:9999"):
            assert client.post("/refresh", headers={"origin": origin}).status_code == 403
        assert client.post("/refresh", headers={"origin": BASE}).status_code == 204


def test_csp_forbids_inline_code(app, service):
    with TestClient(app, base_url=BASE) as client:
        response = client.get(f"/?t={service.gate.new_code()}")
        csp = response.headers["content-security-policy"]
        assert "unsafe" not in csp and "script-src 'self'" in csp
        assert "<script>" not in response.text and " style=" not in response.text


def test_dead_address_leaves_time_for_the_next_one():
    limits = []

    class Network(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, host, port, timeout=None, *args):  # noqa: ASYNC109
            limits.append(timeout)
            if ":" in host:
                raise httpcore.ConnectTimeout
            return httpcore.AsyncMockStream([b"HTTP/1.1 200 OK\r\n\r\nhello"])

    async def resolver(host, port):
        return ["2606:4700::1111", "1.1.1.1"]

    client = safe_client(SafeTransport(GuardedBackend(resolver, Network())))
    assert get(client, "http://two.test/").body == b"hello"
    assert limits == [CONNECT_TIMEOUT, FETCH_TIMEOUT]
