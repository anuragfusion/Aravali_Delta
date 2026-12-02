"""The three-way diff and the 30% halt. Obviously fictitious ids and text."""

from uuid import uuid4

import pytest

from core.hashing.delta import compute_delta
from core.hashing.hashes import chunk_hash
from core.models.ingest import DeltaConfig, HaltForReview, IncomingChunk, LiveChunk

CFG = DeltaConfig(halt_fraction=0.30, halt_min_live_chunks=10)


def inc(text: str, path: str, slot: str | None = None, ordinal: int = 0) -> IncomingChunk:
    return IncomingChunk(
        chunk_hash(text, path),
        slot or path,
        path,
        path,
        ordinal,
        text,
        3,
        "prose",
        "carrier_to_agency",
    )


def live(text: str, path: str, slot: str | None = None) -> LiveChunk:
    return LiveChunk(uuid4(), uuid4(), chunk_hash(text, path), slot or path, 1)


def test_identical_input_is_all_touch() -> None:
    d = compute_delta([live("a", "p1"), live("b", "p2")], [inc("a", "p1"), inc("b", "p2")], CFG)
    assert len(d.to_touch) == 2 and not d.to_embed and not d.replaced and not d.absent


def test_a_moved_chunk_with_unchanged_text_and_path_is_unchanged() -> None:
    d = compute_delta([live("a", "p1")], [inc("a", "p1", ordinal=9)], CFG)
    assert len(d.to_touch) == 1 and not d.to_embed and not d.absent


def test_inserting_a_row_at_the_top_of_a_200_row_table_is_one_new_chunk() -> None:
    rows = [(f"row {i}", f"T > key:{i}") for i in range(200)]
    old = [live(t, p) for t, p in rows]
    new = [inc("fresh", "T > key:new")] + [
        inc(t, p, ordinal=i + 1) for i, (t, p) in enumerate(rows)
    ]
    d = compute_delta(old, new, CFG)
    assert len(d.to_embed) == 1 and len(d.to_touch) == 200 and not d.replaced and not d.absent


def test_changed_text_at_the_same_slot_is_a_replacement_not_an_absence() -> None:
    d = compute_delta([live("old", "p1", "s1")], [inc("new", "p1", "s1")], CFG)
    assert len(d.replaced) == 1 and not d.absent and not d.to_embed


def test_a_missing_chunk_is_only_a_candidate() -> None:
    d = compute_delta([live("a", "p1"), live("b", "p2")], [inc("a", "p1")], CFG)
    assert [c.slot_key for c in d.absent] == ["p2"]


def _wide(n: int) -> list[LiveChunk]:
    return [live(f"t{i}", f"p{i}") for i in range(n)]


def test_halt_fires_above_the_threshold_counting_replacements() -> None:
    old = _wide(10)
    garbled = [inc(f"garbled{i}", f"p{i}") for i in range(4)] + [
        inc(f"t{i}", f"p{i}") for i in range(4, 10)
    ]
    with pytest.raises(HaltForReview) as e:
        compute_delta(old, garbled, CFG)  # 4/10 replaced
    assert e.value.proposed["replaced"] == 4


def test_exactly_the_threshold_does_not_halt() -> None:
    old = _wide(10)
    new = [inc(f"x{i}", f"p{i}") for i in range(3)] + [inc(f"t{i}", f"p{i}") for i in range(3, 10)]
    assert len(compute_delta(old, new, CFG).replaced) == 3


def test_below_the_minimum_count_a_small_source_never_halts() -> None:
    old = _wide(4)
    assert len(compute_delta(old, [], CFG).absent) == 4
