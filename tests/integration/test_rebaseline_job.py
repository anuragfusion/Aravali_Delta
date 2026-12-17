"""Starting a re-baseline and running it through the worker path (ADR 0040). The run points at the bytes
already stored for the source, never at new ones, and a new chunker version is what lets it apply
without the 30% halt. Synthetic tables only ("Row 7", "Column A")."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

import core.chunking.version as version_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest
from core.ingest_trigger import start_rebaseline
from core.models.runs import Queue, TriggerError
from tests.g2c_release_helpers import Enqueued, prose_document, read_pdf_from
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run
from tests.integration.test_ingest_job import q, world

pytestmark = pytest.mark.integration
GLOBAL = "GLOBAL"


async def ingested(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> tuple[Any, Any, UUID]:
    docs[b"v1"] = prose_document(42)
    _, source = await world(engines)
    store = MemStore()
    d = deps(engines, settings, Queue.GLOBAL, store, CountingClassifier())
    run = await start_run(engines, store, tenant=GLOBAL, queue=Queue.GLOBAL, source=source)
    assert (await run_ingest(d, run)).outcome == "ok"
    return d, source, run


async def test_start_rebaseline_points_the_run_at_the_stored_bytes(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, source, first = await ingested(engines, settings, read_pdf_from(monkeypatch))
    enqueued = Enqueued()
    started = await start_rebaseline(engines[DbRole.SERVICE], enqueued, source)
    (row,) = await q(
        engines,
        "SELECT r.mode, r.release_of, r.source_object_key = f.source_object_key"
        " FROM ingestion_runs r, ingestion_runs f WHERE r.run_id = :r AND f.run_id = :f",
        r=started.run_id,
        f=first,
    )
    assert (row[0], row[1], row[2]) == ("rebaseline", None, True)
    assert enqueued.calls == [(started.run_id, Queue.GLOBAL)]


async def test_a_rebaseline_job_under_a_new_chunker_applies_without_halting(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = read_pdf_from(monkeypatch)
    d, source, _ = await ingested(engines, settings, docs)
    docs[b"v1"] = prose_document(42, range(30))  # 30 of 42 rows read differently
    monkeypatch.setattr(version_mod, "CHUNKER_VERSION", "c-test-next")
    started = await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)
    result = await run_ingest(d, started.run_id)
    assert (result.outcome, result.retired) == ("ok", 30)
    (status,) = await q(
        engines, "SELECT status FROM sources_registry WHERE source_id = :s", s=source
    )
    assert status[0] == "active"


async def test_a_rebaseline_refusal_is_recorded_on_the_run(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    started = await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)
    result = await run_ingest(d, started.run_id)  # the chunker version did not change
    assert (result.outcome, result.halt_reason) == ("error", "rebaseline_same_versions")
    (row,) = await q(
        engines,
        "SELECT outcome, halt_reason FROM ingestion_runs WHERE run_id = :r",
        r=started.run_id,
    )
    assert (row[0], row[1]) == ("error", "rebaseline_same_versions")


async def test_start_rebaseline_refuses_a_source_that_never_wrote_a_document(
    engines: Any, settings: Settings
) -> None:
    _, source = await world(engines)
    with pytest.raises(TriggerError) as refused:
        await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)
    assert refused.value.code == "rebaseline_no_document"


async def test_start_rebaseline_refuses_a_halted_source(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE sources_registry SET status = 'halted' WHERE source_id = :s"),
            {"s": source},
        )
    with pytest.raises(TriggerError) as refused:
        await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)
    assert refused.value.code == "rebaseline_source_halted"


async def test_start_rebaseline_refuses_a_busy_source(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)  # still pending
    with pytest.raises(TriggerError) as refused:
        await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)
    assert refused.value.code == "source_busy"


async def test_start_rebaseline_refuses_a_disabled_source(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE sources_registry SET status = 'disabled' WHERE source_id = :s"),
            {"s": source},
        )
    with pytest.raises(TriggerError) as refused:
        await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), source)
    assert refused.value.code == "rebaseline_source_disabled"
