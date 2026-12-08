"""The one-time fetcher over a batch (ops/fetch_sources.py): each outcome lands in its bucket, every
request is an attempt, and one source failing never stops the rest. httpx.MockTransport, no
network; a fake start in place of start_global_run. Fictitious hosts and names."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.crawl import fetch_fetch_targets
from core.models.runs import GlobalRunRequest, TriggerError
from ops.fetch_sources import Fetcher
from tests.conftest import build_settings
from tests.integration.test_source_fetch_state import add

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n" + b"0" * 50


def handler(req: httpx.Request) -> httpx.Response:
    if req.url.path == "/robots.txt":
        return httpx.Response(404)
    code = int(req.url.params.get("code", "200"))
    if code == 0:
        raise httpx.ConnectError("reset", request=req)
    return httpx.Response(code, content=PDF if code == 200 else b"")


async def batch(
    engines: Any,
    codes: list[int],
    html: int = 0,
    refuse: str | None = None,
    crash: Exception | None = None,
) -> tuple[Any, ...]:
    name = f"carrier-{uuid4().hex[:8]}"
    ids = []
    for code in codes:
        sid = await add(engines, name, "active")
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(text("UPDATE sources_registry SET url = url || :q WHERE source_id = :s"),
                            {"q": f"?code={code}", "s": sid})  # fmt: skip
        ids.append(sid)
    for _ in range(html):
        ids.append(await add(engines, name, "active", fmt="html"))
    started: list[GlobalRunRequest] = []

    async def start(req: GlobalRunRequest) -> object:
        if refuse:
            raise TriggerError(refuse, refuse)
        if crash:
            raise crash
        started.append(req)
        return None

    settings = build_settings(fetch_host_delay_seconds=0.0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        f = Fetcher(settings, engines[DbRole.GLOBAL], client, start)
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            targets = {t.source_id: t for t in await fetch_fetch_targets(s, name)}
        outcomes = [await f.one(targets[sid]) for sid in ids]
    return ids, outcomes, started


async def state(engines: Any, sid: Any) -> tuple[Any, ...]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        st = (await s.execute(text("SELECT status, consecutive_failures FROM sources_registry "
                                   "WHERE source_id = :s"), {"s": sid})).one()  # fmt: skip
        tried = await s.scalar(text("SELECT array_agg(status) FROM crawl_attempts WHERE source_id = :s"),
                               {"s": sid})  # fmt: skip
    return (*st, tried)


async def test_a_batch_puts_each_source_in_its_bucket_and_goes_on(engines: Any) -> None:
    ids, outcomes, started = await batch(engines, [403, 404, 503, 0, 200], html=1)
    assert outcomes == [
        "blocked",
        "gone",
        "transient",
        "transient",
        "fetched",
        "unsupported_format",
    ]
    assert [await state(engines, s) for s in ids] == [
        ("blocked", 0, ["blocked"]),
        ("degraded", 1, ["gone"]),  # never had a document: degraded at once
        ("active", 1, ["transient"]),
        ("active", 1, ["transient"]),
        ("active", 0, ["fetched"]),
        ("active", 0, ["unsupported_format"]),  # recorded, not degraded, never requested
    ]
    assert [r.source_id for r in started] == [ids[4]] and started[0].pdf == PDF


async def test_a_pdf_the_trigger_refuses_as_not_a_pdf_is_a_strike(engines: Any) -> None:
    ids, outcomes, _ = await batch(engines, [200], refuse="not_pdf")
    assert outcomes == ["refused_not_pdf"]
    assert await state(engines, ids[0]) == ("active", 1, ["refused_not_pdf"])


async def test_a_busy_source_is_recorded_and_not_a_strike(engines: Any) -> None:
    ids, outcomes, _ = await batch(engines, [200], refuse="source_busy")
    assert await state(engines, ids[0]) == ("active", 0, ["refused_source_busy"])


async def test_a_start_that_fails_unexpectedly_is_still_an_attempt_and_not_a_strike(
    engines: Any,
) -> None:
    """Wave 0, 2026-12-08: the object store refused (no credentials) after a good fetch, and no
    attempt was recorded. Every request is an attempt, whatever fails after it."""
    ids, outcomes, _ = await batch(engines, [200], refuse="boom")
    assert outcomes == ["refused_boom"]  # a TriggerError, as before
    ids, outcomes, _ = await batch(engines, [200], crash=RuntimeError("no credentials"))
    assert outcomes == ["error_RuntimeError"]
    assert await state(engines, ids[0]) == ("active", 0, ["error_RuntimeError"])
