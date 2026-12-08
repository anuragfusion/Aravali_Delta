"""The source list loader's writes (migrations 0033, 0034): carriers are found, never created; a
source already crawled keeps its crawl state; a disabled twin is never matched. Fictitious names."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.reference import upsert_carriers
from core.db.repositories.registry import (
    fetch_carrier_ids,
    fetch_fragment_urls,
    upsert_source_spec,
)
from core.models.ids import uuid7
from core.sources.registry import parse_sources

pytestmark = pytest.mark.integration
GLOBAL = "GLOBAL"


def spec(url: str, carrier: str | None, **kw: str) -> Any:
    row = {"url": url, "carrier": carrier or "", "source_type": "pdf", "market": "Admitted / E&S",
           "crawl_frequency": "weekly", "jurisdictions": "US-AL;US-MS", "lob_hint": "BOP",
           "notes": "a note", "program": "Small business", "division": "", "status": ""}  # fmt: skip
    (s,) = parse_sources([row | kw])
    return s


def url() -> str:
    return f"https://carrier.example/{uuid4().hex}.pdf"


async def source_row(engines: Any, sid: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        r = await s.execute(text("SELECT * FROM sources_registry WHERE source_id = :s"), {"s": sid})
        return dict(r.one()._mapping)


async def carrier(engines: Any, aliases: str = "") -> tuple[str, Any]:
    name = f"carrier-{uuid4().hex[:8]}"
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await upsert_carriers(s, [{"name": name, "country": "US", "aliases": aliases}])
        ids = await fetch_carrier_ids(s, "US")
    return name, ids[name][0]


async def test_a_carrier_is_found_by_its_name_or_its_alias(engines: Any) -> None:
    alias = f"AL-{uuid4().hex[:8]}"
    name, cid = await carrier(engines, aliases=alias)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        ids = await fetch_carrier_ids(s, "US")
    assert ids[name] == [cid] and ids[alias] == [cid]


async def test_seeding_carriers_twice_creates_nothing_new(engines: Any) -> None:
    name, cid = await carrier(engines)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await upsert_carriers(s, [{"name": name, "country": "US", "aliases": ""}])
        ids = await fetch_carrier_ids(s, "US")
    assert ids[name] == [cid]


async def test_a_new_source_is_written_with_its_metadata(engines: Any) -> None:
    name, cid = await carrier(engines)
    u = url()
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        sid, created = await upsert_source_spec(s, spec(u, name), cid)
    r = await source_row(engines, sid)
    assert created and r["url"] == u and r["status"] == "active" and r["carrier_id"] == cid
    assert r["market"] == ["admitted", "surplus_lines"] and r["market_raw"] == "Admitted / E&S"
    assert r["jurisdictions_hint"] == ["US-AL", "US-MS"] and r["expected_format"] == "pdf"
    assert r["source_type"] == "carrier_site" and r["crawl_frequency"].days == 7


async def test_a_parked_row_is_written_parked_without_a_carrier(engines: Any) -> None:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        sid, _ = await upsert_source_spec(s, spec(url(), None, status="parked"), None)
    r = await source_row(engines, sid)
    assert r["status"] == "parked" and r["carrier_id"] is None


async def test_loading_again_never_touches_a_sources_crawl_state(engines: Any) -> None:
    name, cid = await carrier(engines)
    u = url()
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        sid, _ = await upsert_source_spec(s, spec(u, name), cid)
        await s.execute(
            text("UPDATE sources_registry SET etag='e1', last_modified='m1', last_crawled_at=:n, "
                 "status='degraded', consecutive_failures=2 WHERE source_id=:s"),
            {"s": sid, "n": datetime(2026, 1, 1, tzinfo=UTC)},
        )  # fmt: skip
    before = await source_row(engines, sid)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        again, created = await upsert_source_spec(s, spec(u, name, notes="new note"), cid)
    after = await source_row(engines, sid)
    assert again == sid and not created and after["source_note"] == "new note"
    for col in ("etag", "last_modified", "last_crawled_at", "status", "consecutive_failures"):
        assert after[col] == before[col], col


async def test_a_disabled_twin_is_never_matched(engines: Any) -> None:
    name, cid = await carrier(engines)
    u = url()
    old = uuid7()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("INSERT INTO sources_registry (source_id, tenant_id, url, source_type, status) "
                 "VALUES (:s, 'GLOBAL', :u, 'carrier_site', 'disabled')"),
            {"s": old, "u": u},
        )  # fmt: skip
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        sid, created = await upsert_source_spec(s, spec(u, name), cid)
    assert created and sid != old
    assert (await source_row(engines, old))["market"] is None


async def test_a_source_under_another_carrier_is_refused_not_repointed(engines: Any) -> None:
    (a, aid), (b, bid) = await carrier(engines), await carrier(engines)
    u = url()
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await upsert_source_spec(s, spec(u, a), aid)
    with pytest.raises(ValueError, match="carrier"):
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            await upsert_source_spec(s, spec(u, b), bid)


async def test_fragment_urls_lists_only_sources_still_serving(engines: Any) -> None:
    live, dead = url() + "#seg1", url() + "#off1"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for u, st in ((live, "active"), (dead, "disabled")):
            await s.execute(
                text("INSERT INTO sources_registry (source_id, tenant_id, url, source_type, status) "
                     "VALUES (:s, 'GLOBAL', :u, 'carrier_site', :st)"),
                {"s": uuid7(), "u": u, "st": st},
            )  # fmt: skip
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        found = await fetch_fragment_urls(s, GLOBAL)
    assert live in found and dead not in found


@pytest.mark.parametrize(
    ("sets", "constraint"),
    [
        ({"market": "ARRAY[]::text[]", "market_raw": "'x'"}, "market"),
        ({"market": "ARRAY['wholesale']", "market_raw": "'x'"}, "market"),
        ({"jurisdictions_hint": "ARRAY[]::text[]"}, "jurisdictions_hint"),
        ({"expected_format": "'docx'"}, "expected_format"),
        ({"status": "'sleeping'"}, "status"),
    ],
)
async def test_source_metadata_checks_refuse_invalid_values(
    engines: Any, sets: dict[str, str], constraint: str
) -> None:
    cols = {"status": "'active'"} | sets
    with pytest.raises(IntegrityError, match=constraint):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(f"INSERT INTO sources_registry (source_id, tenant_id, url, source_type, "
                     f"{', '.join(cols)}) VALUES (:s, 'GLOBAL', :u, 'carrier_site', "
                     f"{', '.join(cols.values())})"),
                {"s": uuid7(), "u": url()},
            )  # fmt: skip


async def test_a_market_without_what_the_csv_wrote_is_refused(engines: Any) -> None:
    with pytest.raises(IntegrityError, match="sources_market_has_raw"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text("INSERT INTO sources_registry (source_id, tenant_id, url, source_type, status, market) "
                     "VALUES (:s, 'GLOBAL', :u, 'carrier_site', 'active', ARRAY['admitted'])"),
                {"s": uuid7(), "u": url()},
            )  # fmt: skip


async def test_an_empty_alias_list_is_refused(engines: Any) -> None:
    with pytest.raises(IntegrityError, match="aliases"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text("INSERT INTO carriers (carrier_id, name, country, aliases) "
                     "VALUES (:c, 'carrier-Z', 'US', ARRAY[]::text[])"),
                {"c": uuid7()},
            )  # fmt: skip
