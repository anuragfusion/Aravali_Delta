"""The ingest job end to end: real Postgres, the real delta engine, a fake store and classifier."""

from typing import Any

import pytest
from sqlalchemy import text

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest, run_ingest_bounded
from core.models.runs import Queue
from tests.factories import make_carrier, make_source, make_tenant
from tests.ingest_helpers import (
    CountingClassifier,
    MemStore,
    deps,
    start_run,
    table_document,
    unsalted,
)

pytestmark = pytest.mark.integration
GLOBAL = "GLOBAL"


@pytest.fixture
def docs(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, Any]:
    """read_pdf is replaced by a lookup: the bytes name a prepared document."""
    table: dict[bytes, Any] = {}
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table[unsalted(data)])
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
        " count(*) FILTER (WHERE page_start = 1), count(*) FILTER (WHERE provenance ? 'country'),"
        " count(*) FILTER (WHERE chunk_kind <> 'table_row'),"
        " count(*) FILTER (WHERE chunk_kind = 'table_row' AND document_kind IS NULL),"
        " count(*) FILTER (WHERE chunk_kind = 'table_row')"
        " FROM chunk_ledger WHERE source_id = :s",
        s=source,
    )
    live, kinds, authority, kind_set, paged, with_country, other, rows_null, rows = row
    assert live == result.inserted and kinds == 1 and authority == "carrier_published"
    assert paged == live and with_country == live  # carrier country loaded
    # a table row with cells is not classified (ADR 0035); everything else is
    assert kind_set == other and rows_null == rows == 42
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
    # the first run classified only what has no table read behind it (ADR 0035): not the 42 rows
    assert 0 < sum(gw.calls) < 10
    gw.calls.clear()
    second = await run_ingest(
        d,
        await start_run(
            engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source, data=b"v2"
        ),
    )
    assert gw.calls == [], gw.calls  # an edited table row is not sent to the classifier at all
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


async def vectors_of(engines: Any, source: Any) -> list[Any]:
    return await q(
        engines,
        "SELECT count(*), count(DISTINCT embedding_version), min(embedding_model), min(scope_resolution)"
        " FROM vector_store WHERE chunk_id IN (SELECT chunk_id FROM chunk_ledger WHERE source_id = :s)",
        s=source,
    )


async def test_editing_one_row_makes_one_classify_call_and_one_embed_call(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    """The Phase D criterion, complete: calls follow what changed, not the size of the document."""
    docs[b"v1"], docs[b"v2"] = table_document(), table_document(edit=7)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    d = deps(engines, settings, Queue.GLOBAL, store, gw)
    await run_ingest(
        d, await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    )
    first = await q(
        engines,
        "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND state = 'live'",
        s=source,
    )
    assert sum(gw.embed_calls) == first[0][0] and max(gw.embed_calls) <= settings.embed_batch_size
    gw.calls.clear()
    gw.embed_calls.clear()
    await run_ingest(
        d,
        await start_run(
            engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source, data=b"v2"
        ),
    )
    assert (gw.calls, gw.embed_calls) == ([], [1])  # a table row: no classify call, one embed
    live = await q(
        engines,
        "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND state = 'live'",
        s=source,
    )
    assert (await vectors_of(engines, source))[0][0] == live[0][
        0
    ]  # one vector per live chunk, no orphan


async def test_a_second_identical_run_embeds_nothing(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(5)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    d = deps(engines, settings, Queue.GLOBAL, store, gw)
    await run_ingest(
        d, await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    )
    gw.embed_calls.clear()
    await run_ingest(
        d, await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    )
    assert gw.embed_calls == []


async def test_every_vector_names_the_configured_model_and_version(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    await run_ingest(
        deps(engines, settings, Queue.GLOBAL, store, gw),
        await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source),
    )
    count, versions, model, scope = (await vectors_of(engines, source))[0]
    assert count > 3 and versions == 1 and model == settings.embedding_model and scope == "unknown"


async def test_an_embedding_outage_writes_nothing_and_the_run_says_why(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    """`embed` has no fallback: the job fails before the transaction and the queue retries it."""
    from core.llm.errors import GatewayError

    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    gw.embed_fails = True
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    with pytest.raises(GatewayError):
        await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    assert await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s", s=source) == [
        (0,)
    ]
    (row,) = await q(
        engines, "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert row == ("error", "unexpected: GatewayError")


async def test_a_blank_embedding_model_refuses_to_write_a_vector_that_names_nothing(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    blank = settings.model_copy(update={"embedding_model": ""})
    with pytest.raises(ValueError, match="EMBEDDING_MODEL"):
        await run_ingest(deps(engines, blank, Queue.GLOBAL, store, gw), run)
    assert await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s", s=source) == [
        (0,)
    ]


async def test_a_level_two_email_run_embeds_nothing_until_a_human_confirms(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines, "email", scope="tenant")
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.TENANT, source=source)
    await run_ingest(deps(engines, settings, Queue.TENANT, store, gw), run)
    assert gw.embed_calls == [] and (await vectors_of(engines, source))[0][0] == 0


class HangingClassifier(CountingClassifier):
    """A gateway call that never answers: what a 60-page guide looked like to the worker."""

    async def llm_classify(self, system: str, data: str, schema: Any, scope: Any) -> Any:
        import asyncio

        await asyncio.sleep(30)


async def test_a_run_cut_off_by_the_queue_stays_pending_which_is_the_bug(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    # The root cause, pinned: arq cancels the task, CancelledError is not an Exception, so
    # run_ingest's `except Exception` never records anything and the run reads `pending` forever.
    import asyncio

    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), HangingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    d = deps(engines, settings, Queue.GLOBAL, store, gw)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(run_ingest(d, run), 0.3)
    (row,) = await q(
        engines, "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert row == ("pending", None)


async def test_a_run_that_outlives_its_time_budget_is_recorded_as_a_timeout_not_left_pending(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), HangingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    d = deps(engines, settings, Queue.GLOBAL, store, gw)
    result = await run_ingest_bounded(d, run, 0.3)
    assert (result.outcome, result.halt_reason) == ("error", "timeout")
    (row,) = await q(
        engines, "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert row == ("error", "timeout")
    # a timed-out run stores nothing: no chunk, no hash on the source (docs/04: a failed run is not a change)
    assert (await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s", s=source))[
        0
    ][0] == 0


async def test_a_run_that_finishes_inside_its_budget_is_unaffected(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document(3)
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    result = await run_ingest_bounded(deps(engines, settings, Queue.GLOBAL, store, gw), run, 60)
    assert result.outcome == "ok"
