"""Ingest writes the printed legend wordings with level NULL, in the document's own transaction
(ADR 0050, W1). A real guide with a legend; skipped if the sample is absent (ops/fetch_samples.py)."""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.enrichment.legend_collect import collect_legend_candidates
from core.ingest import derive_chunks, run_ingest
from core.ingest_trigger import start_re_enrich
from core.models.runs import Queue
from ops.backfill_legend_entries import backfill_source
from tests.factories import GLOBAL, make_source, make_tenant
from tests.g2c_release_helpers import Enqueued, q
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run

pytestmark = pytest.mark.integration
SAMPLE = Path("tests/fixtures/samples/biberk-appetite-guide-commercial-lines-2021.pdf")
ENTRIES = "SELECT page, kind, mark, wording, evidence, level FROM document_legend_entries"


@pytest.fixture(autouse=True)
def _sample() -> None:
    if not SAMPLE.exists():
        pytest.skip("sample guide not downloaded (ops/fetch_samples.py)")


async def expected(settings: Settings) -> set[tuple[Any, ...]]:
    _, analysis, chunks = await derive_chunks(settings, SAMPLE.read_bytes(), "carrier_published")
    found = collect_legend_candidates(chunks, [m.legend for m in analysis.matrices if m.legend])
    assert found
    return {(c.page, c.kind, c.mark, c.wording, c.evidence, None) for c in found}


async def stored(engines: Any, source: UUID) -> list[Any]:
    return await q(
        engines,
        f"{ENTRIES} WHERE document_id IN (SELECT document_id FROM documents WHERE source_id = :s)",
        s=source,
    )


async def ingest(
    engines: Any, settings: Settings, tenant: str = GLOBAL
) -> tuple[Any, Any, MemStore, Any]:
    global_scope = tenant == GLOBAL
    async with plain_session(engines[DbRole.SERVICE]) as s:
        if not global_scope:
            tenant = await make_tenant(s)
        source = await make_source(s, tenant, "carrier_site" if global_scope else "email")
    store, queue = MemStore(), Queue.GLOBAL if global_scope else Queue.TENANT
    d = deps(engines, settings, queue, store, CountingClassifier())
    run = await start_run(
        engines, store, tenant=tenant, queue=queue, source=source, data=SAMPLE.read_bytes()
    )
    assert (await run_ingest(d, run)).outcome == "ok"
    return d, source, store, queue


async def test_ingest_writes_exactly_the_collected_wordings_with_no_level(
    engines: Any, settings: Settings
) -> None:
    _, source, _, _ = await ingest(engines, settings)
    got = await stored(engines, source)
    assert {tuple(r) for r in got} == await expected(settings)
    assert len(got) == len(await expected(settings))


async def test_a_second_run_on_the_same_bytes_adds_no_entry(
    engines: Any, settings: Settings
) -> None:
    d, source, store, queue = await ingest(engines, settings)
    before = await stored(engines, source)
    run = await start_run(
        engines, store, tenant=GLOBAL, queue=queue, source=source, data=SAMPLE.read_bytes()
    )
    assert (await run_ingest(d, run)).outcome == "noop"
    assert len(await stored(engines, source)) == len(before)


async def test_a_re_enrich_adds_no_entry(engines: Any, settings: Settings) -> None:
    d, source, _, _ = await ingest(engines, settings)
    before = await stored(engines, source)
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, "re_enrich")
    assert (await run_ingest(d, started.run_id)).outcome == "ok"
    assert len(await stored(engines, source)) == len(before)


async def test_a_tenant_document_writes_no_entry(engines: Any, settings: Settings) -> None:
    _, source, _, _ = await ingest(engines, settings, "tenant")
    assert await stored(engines, source) == []


async def counts(engines: Any, source: UUID) -> list[Any]:
    return await q(
        engines,
        "SELECT (SELECT count(*) FROM chunk_ledger WHERE source_id = :s),"
        " (SELECT count(*) FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
        "  WHERE c.source_id = :s), (SELECT count(*) FROM ingestion_runs WHERE source_id = :s)",
        s=source,
    )


async def test_the_backfill_inserts_once_and_touches_nothing_else(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A document ingested before ingest wrote entries: the collector returns none at ingest time."""
    monkeypatch.setattr(ingest_mod, "collect_legend_candidates", lambda *_: ())
    _, source, store, _ = await ingest(engines, settings)
    assert await stored(engines, source) == []
    before = await counts(engines, source)
    engine = engines[DbRole.GLOBAL]
    first = await backfill_source(engine, store, settings, source)
    again = await backfill_source(engine, store, settings, source)
    n = len(await expected(settings))
    assert first == (n, 0) and again == (0, n)
    assert {tuple(r) for r in await stored(engines, source)} == await expected(settings)
    assert await counts(engines, source) == before
