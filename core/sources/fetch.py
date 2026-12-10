"""Fetch one carrier PDF, politely, and say which failure bucket it fell in (owner ruling).

- 403/451: `blocked`. The crawler's location or a WAF refused it, not the source's fault.
- 404/410: `gone`. Degraded at once when the source never had a document; otherwise three strikes.
- a timeout, a reset or a 5xx (and any other status): `transient`, three strikes, document or not.
- bytes that are not a PDF, or over the limit: three strikes, like transient.
robots.txt is obeyed (RFC 9309: a 4xx robots is no rules, a 5xx or unreachable one disallows all).
"""

from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from core.parsing.html import is_html

MAGIC = b"%PDF-"


class Bucket(StrEnum):
    FETCHED = "fetched"
    BLOCKED = "blocked"
    GONE = "gone"
    TRANSIENT = "transient"
    NOT_PDF = "not_pdf"
    TOO_LARGE = "too_large"
    ROBOTS_DISALLOWED = "robots_disallowed"


@dataclass(frozen=True)
class FetchLimits:
    max_bytes: int
    timeout_seconds: float
    user_agent: str


@dataclass(frozen=True)
class Fetched:
    bucket: Bucket
    robots_allowed: bool
    status_code: int | None = None
    body: bytes | None = None
    etag: str | None = None


@dataclass
class Robots:
    """robots.txt per host, read once per fetcher run."""

    by_host: dict[str, RobotFileParser | None] = field(default_factory=dict)

    async def allows(self, client: httpx.AsyncClient, url: str, limits: FetchLimits) -> bool:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self.by_host:
            self.by_host[host] = await _read_robots(client, host, limits)
        rules = self.by_host[host]
        return rules is not None and rules.can_fetch(limits.user_agent, url)


async def _read_robots(
    client: httpx.AsyncClient, host: str, limits: FetchLimits
) -> RobotFileParser | None:
    """None: disallow everything (the file could not be read for a server or network failure)."""
    rules = RobotFileParser()
    try:
        r = await client.get(f"{host}/robots.txt", headers=_headers(limits),
                             timeout=limits.timeout_seconds, follow_redirects=True)  # fmt: skip
    except httpx.HTTPError:
        return None
    if r.status_code >= 500:
        return None
    rules.parse(r.text.splitlines() if r.status_code < 400 else [])
    return rules


def _headers(limits: FetchLimits) -> dict[str, str]:
    return {"user-agent": limits.user_agent}


def bucket_for_status(code: int) -> Bucket:
    if code in (403, 451):
        return Bucket.BLOCKED
    if code in (404, 410):
        return Bucket.GONE
    return Bucket.TRANSIENT  # 5xx, 429, and any status the ruling does not name


def after_failure(
    bucket: Bucket, failures: int, has_document: bool, strikes: int
) -> tuple[str | None, int]:
    """The source's new status (None: unchanged) and consecutive_failures after a failed fetch."""
    if bucket is Bucket.BLOCKED:
        return "blocked", failures
    n = failures + 1
    if bucket is Bucket.GONE and not has_document:
        return "degraded", n
    return ("degraded" if n >= strikes else None), n


async def fetch_pdf(
    client: httpx.AsyncClient, url: str, limits: FetchLimits, robots: Robots, html: bool = False
) -> Fetched:
    """`html`: the source is registered as a server-rendered page, so HTML bytes are what it should
    serve; robots, identity, limits and buckets are the same as for a PDF."""
    if not await robots.allows(client, url, limits):
        return Fetched(Bucket.ROBOTS_DISALLOWED, robots_allowed=False)
    try:
        async with client.stream("GET", url, headers=_headers(limits),
                                 timeout=limits.timeout_seconds, follow_redirects=True) as r:  # fmt: skip
            if r.status_code != 200:
                return Fetched(bucket_for_status(r.status_code), True, r.status_code)
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > limits.max_bytes:
                    return Fetched(Bucket.TOO_LARGE, True, r.status_code)
            etag = r.headers.get("etag")
    except httpx.HTTPError:  # timeouts, resets, protocol errors
        return Fetched(Bucket.TRANSIENT, True)
    # not the format the source is registered as
    if not (is_html(body) if html else body.startswith(MAGIC)):
        return Fetched(Bucket.NOT_PDF, True, 200)
    return Fetched(Bucket.FETCHED, True, 200, bytes(body), etag)
