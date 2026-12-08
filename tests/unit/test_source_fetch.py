"""The one-time fetcher (owner ruling, three failure buckets). httpx.MockTransport: no network.
Fictitious hosts; the bytes are a minimal PDF header, not carrier content."""

import httpx
import pytest

from core.sources.fetch import (
    Bucket,
    FetchLimits,
    Robots,
    after_failure,
    bucket_for_status,
    fetch_pdf,
)

PDF = b"%PDF-1.7\n" + b"0" * 100
LIMITS = FetchLimits(max_bytes=1000, timeout_seconds=5.0, user_agent="Aravali-fetcher/0.1")
URL = "https://carrier.example/guide.pdf"


def client(handler: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def serving(status: int = 200, body: bytes = PDF, robots: str = "") -> object:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots) if robots else httpx.Response(404)
        return httpx.Response(status, content=body, headers={"etag": '"e1"'})

    handler.seen = seen  # type: ignore[attr-defined]
    return handler


@pytest.mark.parametrize(
    ("code", "bucket"),
    [(403, Bucket.BLOCKED), (451, Bucket.BLOCKED), (404, Bucket.GONE), (410, Bucket.GONE),
     (500, Bucket.TRANSIENT), (503, Bucket.TRANSIENT), (429, Bucket.TRANSIENT), (401, Bucket.TRANSIENT)],
)  # fmt: skip
def test_status_codes_fall_into_the_three_buckets(code: int, bucket: Bucket) -> None:
    assert bucket_for_status(code) is bucket


def test_blocked_is_blocked_at_once_whatever_the_count() -> None:
    assert after_failure(Bucket.BLOCKED, failures=0, has_document=True, strikes=3) == ("blocked", 0)


def test_gone_on_a_source_that_never_had_a_document_is_degraded_at_once() -> None:
    assert after_failure(Bucket.GONE, failures=0, has_document=False, strikes=3) == ("degraded", 1)


def test_gone_on_a_source_with_a_document_takes_three_strikes() -> None:
    assert after_failure(Bucket.GONE, failures=0, has_document=True, strikes=3) == (None, 1)
    assert after_failure(Bucket.GONE, failures=2, has_document=True, strikes=3) == ("degraded", 3)


@pytest.mark.parametrize("has_document", [True, False])
@pytest.mark.parametrize("bucket", [Bucket.TRANSIENT, Bucket.NOT_PDF, Bucket.TOO_LARGE])
def test_transient_failures_take_three_strikes_document_or_not(
    bucket: Bucket, has_document: bool
) -> None:
    assert after_failure(bucket, failures=1, has_document=has_document, strikes=3) == (None, 2)
    assert after_failure(bucket, failures=2, has_document=has_document, strikes=3) == (
        "degraded",
        3,
    )


async def test_a_pdf_is_fetched_with_the_generic_user_agent() -> None:
    h = serving()
    async with client(h) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.FETCHED and got.body == PDF and got.etag == '"e1"'
    assert got.robots_allowed is True
    assert {r.headers["user-agent"] for r in h.seen} == {"Aravali-fetcher/0.1"}  # type: ignore[attr-defined]


async def test_bytes_that_are_not_a_pdf_are_not_pdf() -> None:
    async with client(serving(body=b"<html>log in</html>")) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.NOT_PDF and got.body is None


async def test_a_body_over_the_limit_is_dropped_unread() -> None:
    async with client(serving(body=PDF + b"x" * 2000)) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.TOO_LARGE and got.body is None


async def test_a_403_is_blocked() -> None:
    async with client(serving(status=403)) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.BLOCKED and got.status_code == 403


async def test_a_timeout_is_transient() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ReadTimeout("slow", request=req)

    async with client(handler) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.TRANSIENT and got.status_code is None


async def test_a_url_robots_disallows_is_never_requested() -> None:
    h = serving(robots="User-agent: *\nDisallow: /guide.pdf\n")
    async with client(h) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.ROBOTS_DISALLOWED and got.robots_allowed is False
    assert [r.url.path for r in h.seen] == ["/robots.txt"]  # type: ignore[attr-defined]


async def test_robots_that_cannot_be_read_for_a_server_error_disallow_everything() -> None:
    """RFC 9309 2.3.1.4: an unreachable robots.txt (5xx) is a full disallow; a 4xx is no rules."""

    def handler(req: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(503)
            if req.url.path == "/robots.txt"
            else httpx.Response(200, content=PDF)
        )

    async with client(handler) as c:
        got = await fetch_pdf(c, URL, LIMITS, Robots())
    assert got.bucket is Bucket.ROBOTS_DISALLOWED


async def test_robots_is_read_once_per_host() -> None:
    h = serving()
    robots = Robots()
    async with client(h) as c:
        await fetch_pdf(c, URL, LIMITS, robots)
        await fetch_pdf(c, "https://carrier.example/other.pdf", LIMITS, robots)
    assert [r.url.path for r in h.seen].count("/robots.txt") == 1  # type: ignore[attr-defined]
