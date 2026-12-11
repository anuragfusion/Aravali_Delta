"""The embedding backfill (ops/reembed.py, ADR 0053) against real Postgres: a live chunk with no vector
at the generation in force gets one, labelled with its guide, once. Text is obviously synthetic."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from ops.reembed import backfill_source
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration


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


async def test_a_chunk_missing_a_vector_at_the_new_generation_gets_one_labelled_once(
    engines: Any, settings: Settings
) -> None:
    w = await World(engines, settings).build()
    old = w.settings.embedding_version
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
    new = w.settings.model_copy(update={"embedding_version": f"{old}-next", "embedding_model": "test-model"})  # fmt: skip
    rec = Recorder()
    source, _ = w.src["g"]
    wrote = await backfill_source(engines[DbRole.GLOBAL], rec, new, source, w.carrier, "Carrier A")
    assert wrote >= 1 and await count_at(engines, chunk, new.embedding_version) == 1
    assert await count_at(engines, chunk, old) == 1  # the old generation is left as it was
    assert all(t.startswith("Carrier A") for t in rec.texts)  # the guide label leads each text
    again = await backfill_source(engines[DbRole.GLOBAL], rec, new, source, w.carrier, "Carrier A")
    assert again == 0  # idempotent: nothing left to do
