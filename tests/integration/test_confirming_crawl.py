"""A confirming crawl: when the spacing window opens and what it may retire (invariant 3)."""

from datetime import timedelta
from typing import Any

from core.config.settings import Settings
from core.models.ingest import IncomingChunk
from tests.integration.test_ingest_delta import T0, Crawler, chunk, crawler


async def test_the_spacing_window_runs_from_the_first_absence_not_from_the_last_crawl(
    engines: Any, settings: Settings
) -> None:
    """Spacing is 6 h (crawl_interval_seconds). Absent at t, again at t+4h (too soon: waits and must
    leave first_absent_at alone), then at t+8h: 8 h after the first absence but only 4 h after the
    last crawl. If a crawl reset the clock, a source crawled more often than the spacing would never
    retire anything, and nothing would ever say so (owner, 2026-12-10)."""
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    gone = base[:9]
    first = T0 + timedelta(days=1)
    await c.run(gone, first)
    await c.run(gone, first + timedelta(hours=4), not_modified=True)
    (row,) = await c.rows(
        "SELECT first_absent_at, pending_retire_count FROM chunk_ledger "
        "WHERE source_id = :s AND chunk_hash = :h",
        h=base[9].chunk_hash,
    )
    assert (row[0], row[1]) == (first, 1)  # the wait wrote nothing
    res, _ = await c.run(gone, first + timedelta(hours=8), not_modified=True)
    assert res.retired == 1 and await c.count("state = 'live'") == 9


async def _pending_absences(c: Crawler, live: int, absent: int) -> list[IncomingChunk]:
    """A source whose first absences were recorded by a re-baseline (exempt from the halt, ADR 0040):
    the only way more than 30% can be waiting for its confirming crawl."""
    base = [chunk(i) for i in range(live)]
    await c.run(base, raw="same bytes")
    kept = base[: live - absent]
    res, _ = await c.run(
        kept, T0 + timedelta(hours=1), raw="same bytes", version="p2", rebaseline=True
    )
    assert res.outcome == "ok" and await c.count("pending_retire_count = 1") == absent
    return kept


async def test_a_confirming_crawl_of_unchanged_bytes_cannot_retire_over_the_fraction(
    engines: Any, settings: Settings
) -> None:
    """The unchanged path (a 304 or the same hash) used to retire pending absences with no 30% check.
    7 of 20 waiting for confirmation is 35%: the crawl halts and retires none (invariant 3, owner
    2026-12-10)."""
    c = await crawler(engines, settings)
    kept = await _pending_absences(c, 20, 7)
    when = T0 + timedelta(days=2)
    res, _ = await c.run(kept, when, raw="same bytes", version="p2", not_modified=True)
    assert res.outcome == "halted" and res.retired == 0
    assert "7 of 20" in (res.halt_reason or "")
    assert await c.count("state = 'live'") == 20 and await c.count("pending_retire_count = 1") == 7


async def test_a_confirming_crawl_within_the_fraction_still_retires(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    kept = await _pending_absences(c, 20, 5)  # 25%
    res, _ = await c.run(
        kept, T0 + timedelta(days=2), raw="same bytes", version="p2", not_modified=True
    )
    assert (res.outcome, res.retired) == ("noop", 5) and await c.count("state = 'live'") == 15
