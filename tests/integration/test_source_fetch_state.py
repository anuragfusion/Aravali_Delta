"""What the one-time fetcher reads and writes: which sources it takes, every attempt recorded, and a
failure moving only a source the fetcher was allowed to take. Fictitious names."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.crawl import (
    fetch_fetch_targets,
    insert_crawl_attempt,
    touch_source_fetch_result,
)
from core.models.ids import uuid7
from tests.factories import make_document

pytestmark = pytest.mark.integration


async def add(engines: Any, cname: str, status: str, fmt: str | None = "pdf") -> Any:
    sid = uuid7()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        cid = await s.scalar(text("SELECT carrier_id FROM carriers WHERE name = :n"), {"n": cname})
        if cid is None:
            cid = uuid7()
            await s.execute(text("INSERT INTO carriers (carrier_id, name, country) VALUES (:c, :n, 'US')"),
                            {"c": cid, "n": cname})  # fmt: skip
        await s.execute(
            text("INSERT INTO sources_registry (source_id, tenant_id, url, source_type, carrier_id, "
                 "status, expected_format) VALUES (:s, 'GLOBAL', :u, 'carrier_site', :c, :st, :f)"),
            {"s": sid, "u": f"https://carrier.example/{uuid4().hex}.pdf", "c": cid, "st": status, "f": fmt},
        )  # fmt: skip
    return sid


async def row(engines: Any, sid: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        r = await s.execute(text("SELECT * FROM sources_registry WHERE source_id = :s"), {"s": sid})
        return dict(r.one()._mapping)


async def test_the_fetcher_takes_only_active_and_degraded_sources_of_the_named_carrier(
    engines: Any,
) -> None:
    name = f"carrier-{uuid4().hex[:8]}"
    keep = {await add(engines, name, "active"), await add(engines, name, "degraded"),
            await add(engines, name, "active", fmt="html")}  # fmt: skip
    for st in ("blocked", "parked", "halted", "disabled"):
        await add(engines, name, st)
    await add(engines, f"carrier-{uuid4().hex[:8]}", "active")
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        got = await fetch_fetch_targets(s, name)
    assert {t.source_id for t in got} == keep
    assert {t.expected_format for t in got} == {"pdf", "html"}


async def test_a_target_says_whether_its_source_ever_had_a_document(engines: Any) -> None:
    name = f"carrier-{uuid4().hex[:8]}"
    with_doc, without = await add(engines, name, "active"), await add(engines, name, "active")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await make_document(s, "GLOBAL", with_doc)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        got = {t.source_id: t.has_document for t in await fetch_fetch_targets(s, name)}
    assert got == {with_doc: True, without: False}


async def test_every_attempt_is_recorded(engines: Any) -> None:
    sid = await add(engines, f"carrier-{uuid4().hex[:8]}", "active")
    t0 = datetime(2026, 12, 8, tzinfo=UTC)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await insert_crawl_attempt(s, sid, "blocked", t0, None)
        await insert_crawl_attempt(s, sid, "fetched", t0, 1234)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = (await s.execute(text("SELECT status, etag, bytes FROM crawl_attempts WHERE source_id = :s "
                                    "ORDER BY status"), {"s": sid})).all()  # fmt: skip
    assert [tuple(r) for r in got] == [("blocked", None, None), ("fetched", None, 1234)]


async def test_a_failure_sets_status_and_count_and_records_robots(engines: Any) -> None:
    sid = await add(engines, f"carrier-{uuid4().hex[:8]}", "active")
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await touch_source_fetch_result(s, sid, "blocked", 0, robots_allowed=True)
    r = await row(engines, sid)
    assert (r["status"], r["consecutive_failures"], r["robots_allowed"]) == ("blocked", 0, True)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await touch_source_fetch_result(s, sid, None, 2, robots_allowed=False)
    r = await row(engines, sid)
    assert (r["status"], r["consecutive_failures"], r["robots_allowed"]) == ("blocked", 2, False)


async def test_a_failure_never_moves_a_source_halted_or_disabled_meanwhile(engines: Any) -> None:
    sid = await add(engines, f"carrier-{uuid4().hex[:8]}", "halted")
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await touch_source_fetch_result(s, sid, "degraded", 3, robots_allowed=True)
    r = await row(engines, sid)
    assert r["status"] == "halted" and r["consecutive_failures"] == 0
