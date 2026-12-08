"""With the classifier off (the default, ADR 0035) a run makes no classify call and loses no chunk."""

from typing import Any

import pytest

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings
from core.ingest import IngestDeps, run_ingest
from core.models.runs import Queue
from tests.ingest_helpers import CountingClassifier, MemStore, start_run, table_document, unsalted
from tests.integration.test_ingest_job import q, world

pytestmark = pytest.mark.integration


@pytest.fixture
def docs(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, Any]:
    table: dict[bytes, Any] = {}
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table[unsalted(data)])
    return table


async def test_with_the_classifier_off_a_run_makes_no_classify_call_and_quarantines_nothing(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    docs[b"v1"] = table_document()
    tenant, source = await world(engines)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.GLOBAL, source=source)
    off = IngestDeps(
        Queue.GLOBAL,
        engines[DbRole.GLOBAL],
        gw,
        store,
        settings.model_copy(update={"classify_enabled": False}),
    )
    result = await run_ingest(off, run)
    assert result.outcome == "ok" and gw.calls == []
    (row,) = await q(
        engines,
        "SELECT count(*) FILTER (WHERE state = 'live'), count(*) FILTER (WHERE state <> 'live'),"
        " count(*) FILTER (WHERE document_kind IS NOT NULL) FROM chunk_ledger WHERE source_id = :s",
        s=source,
    )
    assert row[0] == result.inserted and row[1] == 0 and row[2] == 0
