"""The three-way diff and the 30% halt. Obviously fictitious ids and text."""

from uuid import uuid4

import pytest

from core.hashing.delta import check_absence_halt, compute_delta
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


def test_below_the_minimum_count_a_partial_change_does_not_halt() -> None:
    old = _wide(4)
    d = compute_delta(old, [inc("t0", "p0"), inc("t1", "p1")], CFG)  # 2 of 4 absent
    assert len(d.absent) == 2


def test_every_live_chunk_vanishing_halts_even_in_a_tiny_source() -> None:
    """A login wall or error page replaces the whole document: nothing survives. The minimum
    count must not let that through, or two stable crawls confirm it and retire everything."""
    with pytest.raises(HaltForReview) as e:
        compute_delta(_wide(3), [inc("Please sign in", "Login")], CFG)
    assert e.value.proposed["absent"] == 3


def test_an_empty_crawl_of_a_source_with_chunks_halts() -> None:
    with pytest.raises(HaltForReview):
        compute_delta(_wide(1), [], CFG)


def test_a_first_crawl_with_nothing_live_never_halts() -> None:
    assert len(compute_delta([], [inc("a", "p1")], CFG).to_embed) == 1


def test_a_small_source_edited_in_place_is_not_a_vanishing() -> None:
    d = compute_delta([live("old", "p1", "s1")], [inc("new", "p1", "s1")], CFG)
    assert len(d.replaced) == 1  # same slot: positively replaced, not absent


RELEASE = DeltaConfig(halt_fraction=0.30, halt_min_live_chunks=10, override_halt=True)


def test_release_skips_only_the_thirty_percent_halt() -> None:
    """A release lifts the fraction check, never the vanishing guard (every live chunk absent)."""
    old = _wide(10)
    garbled = [inc(f"garbled{i}", f"p{i}") for i in range(4)] + [
        inc(f"t{i}", f"p{i}") for i in range(4, 10)
    ]
    assert len(compute_delta(old, garbled, RELEASE).replaced) == 4  # 40%: lifted
    with pytest.raises(HaltForReview) as e:
        compute_delta(old, [inc("Please sign in", "Login")], RELEASE)  # all 10 absent: still halts
    assert e.value.proposed["absent"] == 10
    with pytest.raises(HaltForReview):
        compute_delta(_wide(3), [inc("Please sign in", "Login")], RELEASE)  # whatever the size


def test_a_hash_match_at_a_different_slot_is_a_move_not_an_insert() -> None:
    """Penn National, 2026-12-10: a new chunk first under a heading shifts an unchanged one from |1
    to |2. The unchanged one is matched by hash and MOVED; only the new one is embedded."""
    d = compute_delta(
        [live("a", "H", "H|1"), live("b", "H", "H|2")],
        [inc("x", "H", "H|1"), inc("a", "H", "H|2"), inc("b", "H", "H|3")],
        CFG,
    )
    assert [n.text for n in d.to_embed] == ["x"] and not d.replaced and not d.absent
    assert [(old.slot_key, new.slot_key) for old, new in d.moved] == [
        ("H|1", "H|2"),
        ("H|2", "H|3"),
    ]


def test_a_hash_match_at_the_same_slot_is_not_a_move() -> None:
    d = compute_delta([live("a", "p1")], [inc("a", "p1", ordinal=9)], CFG)
    assert len(d.to_touch) == 1 and not d.moved


def test_a_move_does_not_count_toward_the_halt() -> None:
    """A move changes no answer: every chunk of a heading shifting by one is not a mass change."""
    old = [live(f"t{i}", "H", f"H|{i}") for i in range(10)]
    new = [inc("fresh", "H", "H|0")] + [inc(f"t{i}", "H", f"H|{i + 1}") for i in range(10)]
    d = compute_delta(old, new, CFG)
    assert len(d.moved) == 10 and len(d.to_embed) == 1 and not d.replaced and not d.absent


def test_a_confirming_crawl_may_retire_exactly_the_fraction_but_not_more() -> None:
    cfg = DeltaConfig(0.30, 20, False)
    check_absence_halt(6, 20, cfg)  # 30% exactly: the limit is "more than"
    with pytest.raises(HaltForReview) as halt:
        check_absence_halt(7, 20, cfg)
    assert halt.value.proposed == {"absent": 7, "live": 20}


def test_the_confirming_crawl_guard_spares_a_small_source_and_a_release() -> None:
    check_absence_halt(5, 10, DeltaConfig(0.30, 20, False))  # under the floor, as check_halt
    check_absence_halt(9, 20, DeltaConfig(0.30, 20, True))  # a release lifts the fraction only
    check_absence_halt(0, 20, DeltaConfig(0.30, 20, False))


REBASELINE_RELEASE = DeltaConfig(
    halt_fraction=0.30, halt_min_live_chunks=10, override_halt=True, vanish_released=True
)


def test_a_released_rebaseline_lifts_the_vanish_halt() -> None:
    """ADR 0040 addendum (parser plan D10): a person looked at the vanish-halted re-baseline and
    released it, so every live chunk may be absent from this one run."""
    d = compute_delta(_wide(3), [inc("the same text", "A joined heading")], REBASELINE_RELEASE)
    assert len(d.absent) == 3 and len(d.to_embed) == 1


def test_the_vanish_release_lifts_nothing_else() -> None:
    old = _wide(10)
    garbled = [inc(f"garbled{i}", f"p{i}") for i in range(4)] + [
        inc(f"t{i}", f"p{i}") for i in range(4, 10)
    ]
    only_vanish = DeltaConfig(halt_fraction=0.30, halt_min_live_chunks=10, vanish_released=True)
    with pytest.raises(HaltForReview):
        compute_delta(old, garbled, only_vanish)  # 40% replaced: the fraction halt still holds
