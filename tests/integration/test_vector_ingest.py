"""Through the delta engine: live means a vector, and only the chunks that changed get one."""

from datetime import timedelta
from typing import Any

import pytest

from core.config.settings import Settings
from tests.integration.test_ingest_delta import T0, chunk, crawler

pytestmark = pytest.mark.integration
T1, T2 = T0 + timedelta(hours=1), T0 + timedelta(hours=2)


async def vec_rows(c: Any, where: str = "true") -> list[Any]:
    return await c.rows(
        "SELECT v.chunk_id, l.state, v.embedding_model, v.embedding_version, v.corpus_epoch,"
        " v.scope_resolution FROM vector_store v JOIN chunk_ledger l USING (chunk_id)"
        f" WHERE l.source_id = :s AND {where}"
    )


async def test_every_live_chunk_has_exactly_one_vector_with_the_runs_epoch(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run([chunk(i) for i in range(5)])
    rows = await vec_rows(c)
    assert len(rows) == 5 == await c.count("state = 'live'")
    assert {(r[2], r[3], r[5]) for r in rows} == {("test-model", "t1", "unknown")}
    (epoch,) = await c.rows("SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=c.tenant)
    assert {r[4] for r in rows} == {epoch[0]}  # stamped with the epoch this run produced


async def test_an_edited_chunk_swaps_its_vector_and_an_unchanged_one_keeps_its_own(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run([chunk(0), chunk(1)])
    (kept,) = await vec_rows(c, "l.slot_key = 'slot-0'")
    (old,) = await vec_rows(c, "l.slot_key = 'slot-1'")
    await c.run([chunk(0), chunk(1, "rule 1 edited")], T1)
    assert (await vec_rows(c, "l.slot_key = 'slot-0'")) == [
        kept
    ]  # not rewritten: same row, same epoch
    live = await vec_rows(c, "l.slot_key = 'slot-1'")
    assert len(live) == 1 and live[0][0] != old[0] and live[0][1] == "live"
    assert await c.count("state = 'live'") == 2 and len(await vec_rows(c)) == 2  # no orphan vector


async def test_a_chunk_that_would_go_live_without_a_vector_is_quarantined_and_leaves_its_predecessor(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run([chunk(0)])
    edited = chunk(0, "rule 0 edited")
    await c.run([edited], T1, vectors={})  # the embedding step produced nothing for it
    (row,) = await c.rows(
        "SELECT state, quarantine_reason FROM chunk_ledger WHERE source_id = :s AND chunk_hash = :h",
        h=edited.chunk_hash,
    )
    assert row == ("quarantined", "enrichment_missing: embedding")
    (pred,) = await c.rows(
        "SELECT state, is_stale FROM chunk_ledger WHERE source_id = :s AND chunk_hash = :h",
        h=chunk(0).chunk_hash,
    )
    assert (
        pred == ("live", True) and len(await vec_rows(c)) == 1
    )  # the old text is still searchable


async def test_a_request_with_no_embedding_identity_writes_no_live_chunk(
    engines: Any, settings: Settings
) -> None:
    """Vectors without the model and version that made them are not recordable: fail closed."""
    c = await crawler(engines, settings)
    await c.run([chunk(0)], embedding=None)
    assert await c.count("state = 'live'") == 0 and await vec_rows(c) == []


async def test_a_level_two_chunk_waiting_for_a_human_has_no_vector(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run([chunk(0, authority_type="carrier_to_agency")])
    assert await c.count("quarantine_reason = 'awaiting_human_confirmation'") == 1
    assert await vec_rows(c) == []


async def test_a_chunk_that_failed_for_want_of_a_vector_goes_live_on_the_next_crawl_with_one(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    a = chunk(0)
    await c.run([a], vectors={})
    assert await c.count("quarantine_reason = 'enrichment_missing: embedding'") == 1
    await c.run([a, chunk(1)], T1)  # the document changed, so the failed chunk is tried again
    assert await c.count("state = 'live'") == 2 and len(await vec_rows(c)) == 2
    assert await c.count("state = 'quarantined'") == 0


async def test_retiring_a_chunk_removes_its_vector_in_the_same_transaction(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run([chunk(0), chunk(1)])
    await c.run([chunk(0)], T1)
    await c.run([chunk(0)], T1 + timedelta(hours=7))  # the second independent absence
    assert await c.count("state = 'retired'") == 1
    assert len(await vec_rows(c)) == 1 and await vec_rows(c, "l.state <> 'live'") == []
