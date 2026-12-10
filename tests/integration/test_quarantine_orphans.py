"""A quarantined row whose text AND slot no reading makes any more is retired, with no successor (owner,
2026-12-10, ADR 0044 addendum). Dev: 9 `unreadable_table` blocks of flyer dot motifs stayed quarantined
after the c5 re-baseline read the motif as decoration: the slot is gone, so the successor rule of
ADR 0044 never reaches them, and absence is recorded only for live chunks. Never live, never indexed:
invariant 3 protects served content, and nothing here is deleted."""

from datetime import timedelta
from typing import Any

import pytest

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.ledger import touch_retire_quarantined_orphans
from tests.integration.test_ingest_delta import T0, chunk, crawler
from tests.integration.test_rebaseline import RAW, rebaseline

pytestmark = pytest.mark.integration
MOTIF = chunk(99, "unreadable table p1", is_quarantined=True,
              quarantine_reason="unreadable_table: no_legend")  # fmt: skip


async def seeded(engines: Any, settings: Settings, extra: list[Any]) -> tuple[Any, list[Any]]:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    res, _ = await c.run([*base, *extra], raw=RAW)
    assert res.outcome == "ok"
    return c, base


async def test_a_quarantined_row_whose_slot_no_reading_makes_is_retired_without_a_successor(
    engines: Any, settings: Settings
) -> None:
    c, base = await seeded(engines, settings, [MOTIF])
    res, run = await c.run(base, T0 + timedelta(days=1), raw=RAW, version="p2", rebaseline=True)
    assert (res.outcome, res.inserted, res.retired) == (
        "ok",
        0,
        0,
    )  # the guard counts live rows only
    rows = await c.rows(
        "SELECT state, superseded_by, retired_at IS NOT NULL FROM chunk_ledger"
        " WHERE source_id = :s AND chunk_hash = :h",
        h=MOTIF.chunk_hash,
    )
    assert rows == [("retired", None, True)]
    assert await c.count("state = 'live'") == 10
    counts = "SELECT leftovers_superseded FROM ingestion_runs WHERE run_id = :r"
    assert await c.rows(counts, r=run) == [(1,)]


async def test_a_quarantined_row_this_reading_still_makes_is_never_retired_as_an_orphan(
    engines: Any, settings: Settings
) -> None:
    c, base = await seeded(engines, settings, [MOTIF])
    res = await rebaseline(c, [*base, MOTIF])
    assert res.outcome == "ok"
    assert await c.count("state = 'quarantined'") == 1


async def test_a_live_chunk_whose_slot_vanished_is_only_recorded_absent_never_retired(
    engines: Any, settings: Settings
) -> None:
    """Invariant 3 is untouched: a live chunk missing from one reading waits for two crawls."""
    c, base = await seeded(engines, settings, [MOTIF])
    res = await rebaseline(c, base[:9])
    assert res.outcome == "ok"
    rows = await c.rows(
        "SELECT state, pending_retire_count FROM chunk_ledger WHERE source_id = :s AND slot_key = 'slot-9'"
    )
    assert rows == [("live", 1)]


async def test_an_empty_reading_retires_no_quarantined_row(
    engines: Any, settings: Settings
) -> None:
    """A reading that made nothing (a parse that failed) is no evidence that any slot is gone."""
    c, _ = await seeded(engines, settings, [MOTIF])
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await touch_retire_quarantined_orphans(s, c.source, [], [], T0) == 0
    assert await c.count("state = 'quarantined'") == 1


async def test_a_leftover_names_a_successor_only_when_it_is_of_the_same_lineage(
    engines: Any, settings: Settings
) -> None:
    """A slot is a position, a lineage an identity (owner, 2026-12-10). A quarantined leftover whose
    slot is now held by a chunk of ANOTHER lineage is still retired (its text is in no reading), but
    `superseded_by` stays empty: it must not claim an unrelated chunk as its successor."""
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(5)]
    z = chunk(9, "text only the first reading made", is_quarantined=True,
              quarantine_reason="enrichment_failed: x")  # fmt: skip
    await c.run([*base, z], raw=RAW)
    w = chunk(9, "different text at the same slot")
    res = await rebaseline(c, [*base, w])
    assert res.outcome == "ok"
    rows = await c.rows(
        "SELECT state, superseded_by FROM chunk_ledger WHERE source_id = :s AND chunk_hash = :h",
        h=z.chunk_hash,
    )
    assert rows == [("retired", None)]
