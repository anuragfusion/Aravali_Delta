"""The one-time fetcher over a batch (ops/fetch_sources.py): each outcome lands in its bucket, every
request is an attempt, and one source failing never stops the rest. httpx.MockTransport, no
network; a fake start in place of start_global_run. Fictitious hosts and names."""

from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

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
    if req.url.params.get("page"):  # an html source's page
        return httpx.Response(200, content=b"<html><body><h1>t</h1></body></html>")
    code = int(req.url.params.get("code", "200"))
    if code == 0:
        raise httpx.ConnectError("reset", request=req)
    return httpx.Response(code, content=PDF if code == 200 else b"")


async def batch(  # noqa: PLR0913 - the cases are keywords of one scenario
    engines: Any,
    codes: list[int],
    html: int = 0,
    refuse: str | None = None,
    crash: Exception | None = None,
    store: Any = None,
    refuse_store: str | None = None,
    html_enabled: bool = False,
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
        sid = await add(engines, name, "active", fmt="html")
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(text("UPDATE sources_registry SET url = url || '?page=1' WHERE source_id = :s"),
                            {"s": sid})  # fmt: skip
        ids.append(sid)
    started: list[GlobalRunRequest] = []

    async def start(req: GlobalRunRequest) -> object:
        if refuse:
            raise TriggerError(refuse, refuse)
        if crash:
            raise crash
        started.append(req)
        return None

    async def keep(source_id: UUID, pdf: bytes, html: bool) -> str:
        if refuse_store:
            raise TriggerError(refuse_store, refuse_store)
        key = f"corpus/{source_id}/{sha256(pdf).hexdigest()}.pdf"
        await store.put("GLOBAL", key, pdf)
        return key

    settings = build_settings(fetch_host_delay_seconds=0.0, html_enabled=html_enabled)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        f = Fetcher(settings, engines[DbRole.GLOBAL], client, start, keep if store else None)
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


class Keeper:
    """An object store that only remembers what it was given."""

    def __init__(self) -> None:
        self.kept: dict[str, bytes] = {}

    async def put(self, tenant_id: str, key: str, data: bytes) -> None:
        self.kept[key] = data


async def test_a_fetch_with_no_ingest_stores_the_bytes_and_opens_no_run(engines: Any) -> None:
    """Owner 2026-12-09: bytes are fetched apart from enrichment. The PDF is in the store under the
    ingest's own key, the attempt names it, and no run is started."""
    store = Keeper()
    ids, outcomes, started = await batch(engines, [200], store=store)
    assert outcomes == ["fetched_stored"] and started == []
    (key,) = store.kept
    assert key.startswith(f"corpus/{ids[0]}/") and store.kept[key] == PDF
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = (await s.execute(text("SELECT status, object_key, bytes FROM crawl_attempts "
                                    "WHERE source_id = :s"), {"s": ids[0]})).one()  # fmt: skip
    assert tuple(got) == ("fetched_stored", key, len(PDF))
    assert (await state(engines, ids[0]))[:2] == ("active", 0)  # stored, not a strike


async def test_a_fetch_that_stored_nothing_names_no_object(engines: Any) -> None:
    store = Keeper()
    ids, _, _ = await batch(engines, [403], store=store)
    assert store.kept == {}
    async with plain_session(engines[DbRole.SERVICE]) as s:
        key = await s.scalar(text("SELECT object_key FROM crawl_attempts WHERE source_id = :s"),
                             {"s": ids[0]})  # fmt: skip
    assert key is None


async def test_a_pdf_the_checks_refuse_is_never_stored_even_with_no_ingest(engines: Any) -> None:
    store = Keeper()
    ids, outcomes, _ = await batch(engines, [200], store=store, refuse_store="not_pdf")
    assert outcomes == ["refused_not_pdf"] and store.kept == {}
    assert (await state(engines, ids[0]))[:2] == ("active", 1)  # the trigger's refusal is a strike


async def test_an_html_source_is_ingested_as_html_when_the_format_is_enabled(engines: Any) -> None:
    """One switch for the format, never per carrier: on, every `html` source is fetched and started
    as html; off (the default), it is recorded unsupported_format and never requested."""
    for enabled, want in ((False, "unsupported_format"), (True, "fetched")):
        ids, outcomes, started = await batch(engines, [], html=1, html_enabled=enabled)
        assert outcomes == [want]
        assert [r.html for r in started] == ([True] if enabled else [])
