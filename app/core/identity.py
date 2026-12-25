"""Identity of a news item: (source, guid), or (source, cleaned link) without a guid."""

import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"}


def clean_url(url: str) -> str:
    """Drop tracking parameters, the fragment and the trailing slash."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING
    ]
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/"),
            urlencode(query),
            "",
        )
    )


def item_key(source_id: int, guid: str | None, url: str) -> bytes:
    identity = f"guid:{guid.strip()}" if guid and guid.strip() else f"url:{clean_url(url)}"
    return hashlib.blake2b(f"{source_id}\0{identity}".encode(), digest_size=16).digest()


def bare_host(url: str) -> str:
    """The host without "www."; empty if the address has none."""
    return (urlsplit(url).hostname or "").removeprefix("www.")
