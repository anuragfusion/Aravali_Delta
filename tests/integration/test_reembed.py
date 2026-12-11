"""The embedding backfill (ops/reembed.py, ADR 0053) against real Postgres: a live chunk with no vector
at the generation in force gets one, labelled with its guide, once. The guide's title is read from the
bytes the source's last write stored, as an ingest reads it. Chunk text is obviously synthetic; the
stored bytes are a real page from tests/fixtures."""

from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.enrichment.guide_label import guide_label
from core.ingest import derive_chunks
from core.models.context import GLOBAL
from ops.reembed import Ports, backfill_source, stored_label
from tests.ingest_helpers import MemStore
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration
GUIDE = Path(__file__).parents[1] / "fixtures" / "html" / "axis-allied-health-appetite.html"


class Recorder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]:
        self.texts += texts
        return [[1.0] + [0.0] * 1023 for _ in texts]


async def count_at(engines: Any, chunk: Any, version: str) -> int:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = await s.scalar(
            text(
                "SELECT count(*) FROM vector_store WHERE chunk_id = :c AND embedding_version = :v"
            ),
            {"c": chunk, "v": version},
        )
    return int(n or 0)


async def a_chunk_without_a_new_vector(engines: Any, settings: Settings) -> tuple[World, UUID, Settings]:  # fmt: skip
    w = await World(engines, settings).build()
    chunk = await w.add("g", "a guide row", axis(0))  # its vector is at the old generation only
    # the scope an ingest records on the ledger row, which the vector writer copies (migration 0021)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "UPDATE chunk_ledger SET provenance = provenance"
                ' || \'{"scope_resolution": {"value": "expanded"}}\'::jsonb WHERE chunk_id = :c'
            ),
            {"c": chunk},
        )
    new = w.settings.model_copy(update={"embedding_version": f"{w.version}-next", "embedding_model": "test-model"})  # fmt: skip
    return w, chunk, new


async def store_a_write(engines: Any, source: UUID, store: MemStore, data: bytes) -> None:
    """The source's last `ok` run, and the bytes it stored."""
    key = f"global/{source}/guide"
    await store.put(GLOBAL, key, data)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_id,"
                " source_object_key, outcome, created_at, finished_at)"
                " VALUES (:r, :t, 'global-ingest', :tr, :s, :k, 'ok', now(), now())"
            ),
            {"r": uuid4(), "t": GLOBAL, "tr": uuid4(), "s": source, "k": key},
        )


async def test_a_chunk_missing_a_vector_at_the_new_generation_gets_one_labelled_once(
    engines: Any, settings: Settings
) -> None:
    w, chunk, new = await a_chunk_without_a_new_vector(engines, settings)
    rec = Recorder()
    ports = Ports(engines[DbRole.GLOBAL], rec, MemStore(), new)
    source, _ = w.src["g"]
    wrote = await backfill_source(ports, source, w.carrier, "Carrier A")
    assert wrote >= 1 and await count_at(engines, chunk, new.embedding_version) == 1
    assert await count_at(engines, chunk, w.version) == 1  # the old generation is left as it was
    # no write stored any bytes: the label is what is known, the carrier
    assert all(t.startswith("Carrier A\n") for t in rec.texts)
    again = await backfill_source(ports, source, w.carrier, "Carrier A")
    assert again == 0  # idempotent: nothing left to do


async def test_the_title_comes_from_the_stored_bytes_as_an_ingest_reads_them(
    engines: Any, settings: Settings
) -> None:
    w, _, new = await a_chunk_without_a_new_vector(engines, settings)
    source, _ = w.src["g"]
    store, data = MemStore(), GUIDE.read_bytes()
    await store_a_write(engines, source, store, data)
    _, _, chunks = await derive_chunks(new, data, "carrier_published")
    at_ingest = guide_label("Carrier A", chunks)
    assert at_ingest != "Carrier A"  # the page has a title for the label to carry
    ports = Ports(engines[DbRole.GLOBAL], Recorder(), store, new)
    assert await stored_label(ports, source, "Carrier A") == at_ingest
    rec = Recorder()
    await backfill_source(Ports(engines[DbRole.GLOBAL], rec, store, new), source, w.carrier, "Carrier A")  # fmt: skip
    assert rec.texts and all(t.startswith(f"{at_ingest}\n") for t in rec.texts)
