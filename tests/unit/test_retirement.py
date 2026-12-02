"""Two independent crawls retire; one never does."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from core.hashing.retirement import advance_absence
from core.models.ingest import AbsencePolicy, LiveChunk, Versions

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)
V = Versions("p1", "n1")
POL = AbsencePolicy(DAY, 2)


def chunk(**over: Any) -> LiveChunk:
    base: dict[str, Any] = {
        "chunk_id": uuid4(),
        "lineage_id": uuid4(),
        "chunk_hash": "h",
        "slot_key": "s",
        "revision": 1,
    }
    return LiveChunk(**(base | over))


def pending() -> LiveChunk:
    return chunk(
        pending_retire_count=1,
        first_absent_at=T0,
        absent_parser_version="p1",
        absent_normaliser_version="n1",
    )


def test_a_single_crawl_never_retires() -> None:
    d = advance_absence(chunk(), T0, V, POL)
    assert (d.action, d.pending_retire_count, d.first_absent_at) == ("record", 1, T0)


def test_a_second_independent_crawl_retires() -> None:
    assert advance_absence(pending(), T0 + 2 * DAY, V, POL).action == "retire"


def test_a_second_crawl_too_soon_counts_for_nothing() -> None:
    assert advance_absence(pending(), T0 + timedelta(minutes=5), V, POL).action == "wait"


def test_a_parser_version_change_resets_the_count_to_one() -> None:
    d = advance_absence(pending(), T0 + 2 * DAY, Versions("p2", "n1"), POL)
    assert (d.action, d.pending_retire_count, d.parser_version) == ("record", 1, "p2")


def test_a_normaliser_version_change_resets_the_count_to_one() -> None:
    d = advance_absence(pending(), T0 + 2 * DAY, Versions("p1", "n2"), POL)
    assert (d.action, d.pending_retire_count) == ("record", 1)


def test_three_confirmations_need_three_crawls() -> None:
    d = advance_absence(pending(), T0 + 2 * DAY, V, AbsencePolicy(DAY, 3))
    assert (d.action, d.pending_retire_count) == ("record", 2)


def test_an_upload_revision_retires_in_the_same_run() -> None:
    assert advance_absence(chunk(), T0, V, POL, is_upload=True).action == "retire"
