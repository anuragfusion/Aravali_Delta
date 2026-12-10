"""A hash match whose slot moved is moved, not superseded (owner, 2026-12-10, ADR 0049).

Dev, 2026-12-10: a re-baseline of a Penn National PDF rolled back on `chunk_ledger_live_slot`. A new
chunk came first under a heading, so an unchanged chunk's occurrence slot went from |1 to |2; the
hash match kept the live row at |1 and the new chunk was inserted on top of it. Synthetic text only.
"""

from datetime import timedelta
from typing import Any

import pytest

from core.config.settings import Settings
from core.models.ingest import IncomingChunk
from tests.integration.test_ingest_delta import T0, Crawler, chunk, crawler

pytestmark = pytest.mark.integration
HOUR = timedelta(hours=1)  # a move-only reading of the same text needs a body that differs (Gate 1)
ROW = "SELECT chunk_id, slot_key, state, revision, lineage_id, superseded_by FROM chunk_ledger "


def at(c: IncomingChunk, slot: str) -> IncomingChunk:
    return chunk(c.ordinal, slot_key=slot)


async def live_by_hash(c: Crawler, h: str) -> list[Any]:
    return await c.rows(ROW + "WHERE source_id = :s AND chunk_hash = :h", h=h)


async def test_a_chunk_whose_slot_moved_keeps_its_id_and_moves_its_slot(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(3)]
    await c.run(base)
    ((before, *_),) = await live_by_hash(c, base[0].chunk_hash)
    res, _ = await c.run([at(base[0], "slot-7"), *base[1:]], T0 + HOUR, body="moved")
    assert (res.outcome, res.inserted, res.retired) == ("ok", 0, 0)
    (row,) = await live_by_hash(c, base[0].chunk_hash)
    assert (row.chunk_id, row.slot_key, row.state) == (before, "slot-7", "live")


async def test_two_chunks_that_swap_slots_do_not_collide(engines: Any, settings: Settings) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(3)]
    await c.run(base)
    swapped = [at(base[0], "slot-1"), at(base[1], "slot-0"), base[2]]
    res, _ = await c.run(swapped, T0 + HOUR, body="swapped")
    assert res.outcome == "ok"
    rows = await c.rows(ROW + "WHERE source_id = :s ORDER BY slot_key")
    assert [(r.slot_key, r.state) for r in rows] == [
        ("slot-0", "live"),
        ("slot-1", "live"),
        ("slot-2", "live"),
    ]
    (a,) = await live_by_hash(c, base[0].chunk_hash)
    assert a.slot_key == "slot-1"


async def test_a_moved_chunk_is_not_superseded_and_keeps_its_vector(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(3)]
    await c.run(base)
    ((before, _, _, _, lineage, _),) = await live_by_hash(c, base[0].chunk_hash)
    await c.run([at(base[0], "slot-7"), *base[1:]], T0 + HOUR, body="moved")
    (row,) = await live_by_hash(c, base[0].chunk_hash)  # one row: nothing new was written
    assert (row.chunk_id, row.revision, row.lineage_id, row.superseded_by) == (
        before,
        1,
        lineage,
        None,
    )
    vectors = await c.rows("SELECT count(*) FROM vector_store WHERE chunk_id = :c", c=before)
    assert vectors[0][0] == 1 and await c.count() == 3


def penn_national() -> tuple[list[IncomingChunk], list[IncomingChunk]]:
    """An unchanged chunk at H|1 shifted to H|2 by a new chunk that now comes first."""
    base = [chunk(0, slot_key="H|1"), chunk(1), chunk(2)]
    fresh = chunk(9, "a new paragraph first under the heading", slot_key="H|1")
    return base, [fresh, at(base[0], "H|2"), *base[1:]]


async def assert_shifted(c: Crawler, base: list[IncomingChunk], res: Any) -> None:
    assert (res.outcome, res.inserted, res.retired) == ("ok", 1, 0)
    (moved,) = await live_by_hash(c, base[0].chunk_hash)
    assert (moved.slot_key, moved.state, moved.revision) == ("H|2", "live", 1)
    assert await c.count("state = 'live' AND slot_key = 'H|1'") == 1


async def test_an_unchanged_chunk_shifted_by_a_new_chunk_does_not_collide(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base, shifted = penn_national()
    await c.run(base)
    res, _ = await c.run(shifted, T0 + HOUR)
    await assert_shifted(c, base, res)


async def test_a_rebaseline_that_shifts_an_unchanged_chunk_does_not_collide(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base, shifted = penn_national()
    await c.run(base, raw="the same bytes")
    res, _ = await c.run(shifted, T0 + HOUR, raw="the same bytes", version="p2", rebaseline=True)
    await assert_shifted(c, base, res)


async def test_a_move_onto_an_absent_chunks_slot_parks_it_live_and_recorded(
    engines: Any, settings: Settings
) -> None:
    """The slot a chunk moves to can still be held by a chunk this reading no longer makes. That
    chunk stays live (invariant 3: one crawl never retires) on a parked slot no reading makes, and
    its absence is recorded as for any absent chunk."""
    c = await crawler(engines, settings)
    base = [chunk(0, slot_key="H|1"), chunk(1, slot_key="H|2"), chunk(2)]
    await c.run(base)
    fresh = chunk(9, "a new paragraph first under the heading", slot_key="H|1")
    res, _ = await c.run([fresh, at(base[0], "H|2"), base[2]], T0 + HOUR)
    assert (res.outcome, res.inserted, res.retired) == ("ok", 1, 0)
    ((moved_slot,),) = await c.rows(
        "SELECT slot_key FROM chunk_ledger WHERE source_id = :s AND chunk_hash = :h",
        h=base[0].chunk_hash,
    )
    (gone,) = await c.rows(
        "SELECT slot_key, state, pending_retire_count FROM chunk_ledger "
        "WHERE source_id = :s AND chunk_hash = :h",
        h=base[1].chunk_hash,
    )
    assert moved_slot == "H|2"
    assert gone.state == "live" and gone.pending_retire_count == 1
    assert gone.slot_key.startswith("H|2#") and await c.count("state = 'live'") == 4


async def test_a_parked_chunk_returns_to_a_slot_on_the_next_reading_with_the_same_id(
    engines: Any, settings: Settings
) -> None:
    """The point of the two-crawl rule: a chunk parked by one reading is not dead. If the next reading
    makes its text again it keeps its id, lineage and vector, takes a slot, and its absence is cleared
    (owner, 2026-12-10). A parked chunk that could not come back would have died of one bad reading."""
    c = await crawler(engines, settings)
    a, b = chunk(0), chunk(1)
    await c.run([a, b])
    ((b_id, *_),) = await live_by_hash(c, b.chunk_hash)
    new = chunk(7, "a chunk that arrives first")
    await c.run([new, at(a, "slot-1")], T0 + HOUR, body="r2")  # A moves onto B's slot, B is parked
    (parked,) = await live_by_hash(c, b.chunk_hash)
    assert parked.slot_key.startswith("slot-1#parked:") and parked.state == "live"
    res, _ = await c.run([new, at(a, "slot-1"), at(b, "slot-2")], T0 + 2 * HOUR, body="r3")
    assert (res.outcome, res.inserted, res.retired) == ("ok", 0, 0)
    (back,) = await live_by_hash(c, b.chunk_hash)
    assert (back.chunk_id, back.slot_key, back.lineage_id) == (b_id, "slot-2", parked.lineage_id)
    assert await c.count("(pending_retire_count > 0 OR first_absent_at IS NOT NULL)") == 0
