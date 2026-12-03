"""The ingest job end to end: real Postgres, the real delta engine, a fake store and classifier."""

from typing import Any

import pytest
from sqlalchemy import text

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest
from core.models.runs import Queue
from tests.factories import make_carrier, make_source, make_tenant
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run, table_document

pytestmark = pytest.mark.integration
GLOBAL = "GLOBAL"


@pytest.fixture
def docs(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, Any]:
    """read_pdf is replaced by a lookup: the bytes name a prepared document."""
    table: dict[bytes, Any] = {}
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table[data])
    return table


async def world(
    engines: Any, source_type: str = "carrier_site", scope: str = GLOBAL
) -> tuple[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = scope if scope == GLOBAL else await make_tenant(s)
        carrier = await make_carrier(s)
        source = await make_source(s, tenant, source_type, carrier)
    return tenant, source


async def q(engines: Any, sql: str, **p: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), p)).all())


async def test_a_global_carrier_run_ends_with_live_enriched_chunks(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document()
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    result = await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    assert result.outcome == "ok" and result.inserted > 42
    (row,) = await q(
        engines,
        "SELECT count(*) FILTER (WHERE state = 'live'), count(DISTINCT authority_type),"
        " min(authority_type), count(*) FILTER (WHERE document_kind = 'appetite'),"
        " count(*) FILTER (WHERE page_start = 1), count(*) FILTER (WHERE provenance ? 'country')"
        " FROM chunk_ledger WHERE source_id = :s",
        s=source,
    )
    live, kinds, authority, kind_set, paged, with_country = row
    assert live == result.inserted and kinds == 1 and authority == "carrier_published"
    assert kind_set == live and paged == live and with_country == live  # carrier country loaded
    assert (await q(engines, "SELECT outcome FROM ingestion_runs WHERE run_id = :r", r=run))[0][
        0
    ] == "ok"


async def test_an_identical_second_run_is_a_noop_with_no_model_call(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document()
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    d = deps(engines, settings, Queue.GLOBAL, store, gw)
    await run_ingest(
        d, await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    )
    calls_after_first = list(gw.calls)
    again = await run_ingest(
        d, await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    )
    assert (again.outcome, again.inserted, again.retired) == ("noop", 0, 0)
    assert gw.calls == calls_after_first  # not one more call


async def test_editing_one_row_of_a_42_row_table_makes_one_classify_call_with_one_row(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    """The PLAN criterion for Phase D, through the whole job: calls follow the edit, not the size."""
    docs[b"v1"], docs[b"v2"] = table_document(), table_document(edit=7)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    d = deps(engines, settings, Queue.GLOBAL, store, gw)
    await run_ingest(
        d, await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    )
    assert sum(gw.calls) > 42  # the first run classified everything, in batches of 20
    gw.calls.clear()
    second = await run_ingest(
        d,
        await start_run(
            engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source, data=b"v2"
        ),
    )
    assert gw.calls == [1], gw.calls
    assert (second.outcome, second.inserted, second.retired) == ("ok", 1, 1)
    old = await q(
        engines,
        "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND state = 'retired'",
        s=source,
    )
    assert old[0][0] == 1  # superseded, never deleted


async def test_an_email_source_is_carrier_to_agency_and_waits_for_a_human(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines, "email", scope="tenant")
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.TENANT, source=source)
    result = await run_ingest(deps(engines, settings, Queue.TENANT, store, gw), run)
    assert result.outcome == "ok"
    rows = await q(
        engines,
        "SELECT DISTINCT state, quarantine_reason, authority_type, authority_rank"
        " FROM chunk_ledger WHERE source_id = :s",
        s=source,
    )
    assert rows == [("quarantined", "awaiting_human_confirmation", "carrier_to_agency", 50)]


async def test_a_tenant_upload_is_refused_before_a_byte_is_read(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    """Upload may be the agency's SOP or a carrier's public PDF: no authority is guessed."""
    tenant, source = await world(engines, "upload", scope="tenant")
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.TENANT, source=source)
    result = await run_ingest(deps(engines, settings, Queue.TENANT, store, gw), run)
    assert (result.outcome, result.halt_reason) == ("error", "unsupported_authority: upload")
    assert store.calls == [] and gw.calls == []
    assert await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s", s=source) == [
        (0,)
    ]
    (row,) = await q(
        engines, "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert row == ("error", "unsupported_authority: upload")


async def test_an_oversized_object_is_refused_on_its_reported_size_without_being_read(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    store.reported_size = settings.max_pdf_bytes + 1
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    result = await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    assert result.halt_reason == "too_large" and store.calls == ["size"]  # never "get"
    (row,) = await q(
        engines, "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert row == ("error", "too_large")


async def test_a_document_with_too_many_pages_is_recorded_not_skipped(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    d = deps(engines, settings.model_copy(update={"max_pdf_pages": 0}), Queue.GLOBAL, store, gw)
    assert (await run_ingest(d, run)).halt_reason == "too_many_pages"
    assert gw.calls == []


async def test_an_unexpected_failure_is_recorded_by_class_only_and_still_raised(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(data: bytes) -> Any:
        raise RuntimeError("Roofing - GL: Preferred (document text that must not be stored)")

    monkeypatch.setattr(ingest_mod, "read_pdf", boom)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    with pytest.raises(RuntimeError):
        await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    (row,) = await q(
        engines, "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert row == ("error", "unexpected: RuntimeError")


async def test_a_run_with_no_source_is_refused_with_its_reason(
    engines: Any, settings: Settings
) -> None:
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=GLOBAL, queue=Queue.GLOBAL, source=None)
    result = await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    assert result.halt_reason == "run_has_no_source"
