"""The dry-run re-baseline's pure parts: which guard would stop a re-baseline, how the delta is tallied
and what a summary line carries. Hand-built deltas with fictitious ids; no database, no store."""

from dataclasses import replace
from uuid import uuid4

import pytest

from core.models.ingest import Delta, DeltaConfig, IncomingChunk, LiveChunk
from ops.dry_rebaseline import DryRun, halts, rows_check, summary_row, tally

pytestmark = pytest.mark.unit
CFG = DeltaConfig(halt_fraction=0.30, halt_min_live_chunks=20)


def live(n: int, pending: int = 0) -> list[LiveChunk]:
    return [LiveChunk(uuid4(), uuid4(), f"h{i}", f"s{i}", 1, pending) for i in range(n)]


def new(n: int) -> tuple[IncomingChunk, ...]:
    return tuple(
        IncomingChunk(
            f"n{i}", f"t{i}", "H > Text", "H", 0, "Alpha", 1, "prose", "carrier_published"
        )
        for i in range(n)
    )


def delta(kept: list[LiveChunk], absent: list[LiveChunk], added: int = 0) -> Delta:
    return Delta(new(added), tuple((k, new(1)[0]) for k in kept), (), tuple(absent))


def test_every_live_chunk_absent_and_none_kept_is_the_vanish_halt() -> None:
    chunks = live(3)
    assert halts(delta([], chunks), 3, CFG) == ["vanish"]


def test_one_kept_chunk_is_not_a_vanish() -> None:
    chunks = live(3)
    assert halts(delta(chunks[:1], chunks[1:]), 3, CFG) == []


def test_absences_over_30_percent_of_a_large_source_need_a_second_release_later() -> None:
    chunks = live(30)
    assert halts(delta(chunks[:20], chunks[20:]), 30, CFG) == ["confirm_over_30pct"]


def test_the_confirming_crawl_counts_the_new_chunks_as_live_too() -> None:
    chunks = live(30)  # 10 absent of 30 + 5 new = 28.6%, under the limit
    assert halts(delta(chunks[:20], chunks[20:], added=5), 30, CFG) == []


def test_a_source_under_the_floor_never_needs_the_second_release() -> None:
    chunks = live(10)
    assert halts(delta(chunks[:5], chunks[5:]), 10, CFG) == []


def test_rows_that_vanish_halt_and_rows_that_fall_only_flag() -> None:
    assert rows_check(12, 0, 0.5) == ("rows_vanished", ["rows_vanished"])
    assert rows_check(10, 4, 0.5) == ("rows_dropped", [])
    assert rows_check(None, 0, 0.5) == ("no_rows", [])
    assert rows_check(10, 9, 0.5) == ("ok", [])


def test_the_tally_separates_new_absences_from_ones_already_pending() -> None:
    fresh, pending = live(2), live(3, pending=1)
    t = tally(delta(live(4), [*fresh, *pending], added=1))
    assert t == {
        "kept": 4, "replaced": 0, "new": 1, "quarantined": 0, "absent_new": 2, "absent_pending": 3,
    }  # fmt: skip


def test_a_chunk_read_again_as_quarantined_is_not_new_and_never_counts_as_live() -> None:
    held = replace(new(1)[0], chunk_hash="q", is_quarantined=True)
    chunks = live(30)  # 10 absent of 30 live; the quarantined chunk does not dilute the share
    d = Delta((held,), tuple((k, new(1)[0]) for k in chunks[:20]), (), tuple(chunks[20:]))
    assert tally(d)["new"] == 0 and tally(d)["quarantined"] == 1
    assert halts(d, 30, CFG) == ["confirm_over_30pct"]


def test_a_summary_line_carries_the_counts_and_the_halts_without_the_samples() -> None:
    run = DryRun(
        carrier="Carrier A", file="guide.pdf", source_id="sid", chunker="c7", live=30, kept=20,
        replaced=0, new=0, quarantined=0, absent_new=10, absent_pending=0, rows_before=5,
        rows_after=5, rows_verdict="ok", halts=["confirm_over_30pct"],
        samples={"added": [{"path": "H", "text": "Alpha"}]},
    )  # fmt: skip
    row = summary_row(run)
    assert row["absent_new"] == 10 and row["halts"] == "confirm_over_30pct" and "samples" not in row
