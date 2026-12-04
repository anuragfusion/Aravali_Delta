"""Rows are written with their chunk, in its transaction, and follow its state (ADR 0027).

Obviously fictitious ids and labels: these tests check columns and scope, not appetite."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.appetite import fetch_live_appetite, insert_appetite_rows
from core.db.repositories.reference import upsert_lob
from core.enrichment.wording import LOB_NAMES
from core.models.appetite import AppetiteDraft
from core.models.ids import uuid7
from core.models.ingest import NewChunk, Versions
from tests.factories import GLOBAL, make_carrier, make_chain, make_source, make_tenant
from tests.integration.test_ingest_delta import Crawler, chunk

pytestmark = pytest.mark.integration
DRAFT = AppetiteDraft("BOP", "Class A", "target", "Preferred", 0.9, "Class A: Preferred", 1)
NOW = datetime(2026, 1, 1, tzinfo=UTC)


async def _lobs(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await upsert_lob(s, [{"code": k, "name": v} for k, v in LOB_NAMES.items()])


def _new(chunk_id: UUID, source: UUID, state: str, **over: Any) -> NewChunk:
    c = chunk(
        1, "Class A: Preferred", authority_type="carrier_published", appetite=(DRAFT,), **over
    )
    return NewChunk(
        GLOBAL, source, uuid7(), chunk_id, uuid7(), 1, c, state, None, Versions("p", "n"), NOW
    )


async def test_a_stated_list_is_one_row_per_state_and_a_live_chunk_reads_back(
    engines: Any,
) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source, _, chunk_id = await make_chain(s, GLOBAL)
        new = _new(chunk_id, source, "live", jurisdiction_mode="explicit_inclusion",
                   jurisdictions=("US-CA", "US-TX"))  # fmt: skip
        assert await insert_appetite_rows(s, new, carrier) == 2
        got = await fetch_live_appetite(s, carrier, "BOP")
    assert sorted(r["jurisdiction_code"] for r in got) == ["US-CA", "US-TX"]
    assert got[0]["provenance"]["raw_label"] == "Preferred"


async def test_an_unknown_scope_is_one_row_with_no_state_never_all_states(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source, _, chunk_id = await make_chain(s, GLOBAL)
        await insert_appetite_rows(s, _new(chunk_id, source, "live"), carrier)
        (row,) = await fetch_live_appetite(s, carrier)
    assert row["jurisdiction_code"] is None and row["jurisdiction_mode"] == "unknown"


async def test_a_retired_chunk_takes_its_rows_out_of_the_read(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source, _, chunk_id = await make_chain(s, GLOBAL)
        await insert_appetite_rows(s, _new(chunk_id, source, "live"), carrier)
        await s.execute(
            text("UPDATE chunk_ledger SET state='retired', retired_at=now() WHERE chunk_id=:c"),
            {"c": chunk_id},
        )
        assert await fetch_live_appetite(s, carrier) == []


async def test_a_level_two_ingest_writes_its_rows_quarantined(
    engines: Any, settings: Settings
) -> None:
    """The delta engine hook: the chunk is quarantined until a human confirms it (invariant 19),
    so its rows are, and the live read does not return them."""
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier, tenant = await make_carrier(s), await make_tenant(s)
        source = await make_source(s, tenant, "email", carrier)
    c = Crawler(engines, settings, tenant, source)
    ch = replace(
        chunk(1, "Class A: Preferred", authority_type="carrier_to_agency"), appetite=(DRAFT,)
    )
    await c.run([ch])
    (row,) = await c.rows(
        "SELECT state, source_confirmed, authority_type, jurisdiction_mode FROM appetite_rows"
        " WHERE source_chunk_id IN (SELECT chunk_id FROM chunk_ledger WHERE source_id = :s)"
    )
    assert tuple(row) == ("quarantined", False, "carrier_to_agency", "unknown")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await fetch_live_appetite(s, carrier) == []


async def test_a_prepared_documents_decline_answer_is_stored_with_it(
    engines: Any, settings: Settings
) -> None:
    """True, False and None all reach `documents.can_express_decline` unchanged (invariant 17)."""
    results = []
    for value in (True, False, None):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            tenant = await make_tenant(s)
            source = await make_source(s, tenant, "carrier_site")
        c = Crawler(engines, settings, tenant, source)
        await c.run([chunk(1)], can_express_decline=value)
        (row,) = await c.rows("SELECT can_express_decline FROM documents WHERE source_id = :s")
        results.append(row[0])
    assert results == [True, False, None]
