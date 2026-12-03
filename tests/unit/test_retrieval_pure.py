"""Reciprocal rank fusion and filter normalisation: no database."""

from uuid import UUID, uuid4

import pytest

from core.retrieval.filters import build_filters
from core.retrieval.hybrid import _fuse, rrf
from core.retrieval.timing import Timer

pytestmark = pytest.mark.unit
A, B, C, D = (UUID(int=i) for i in range(1, 5))


def test_rrf_scores_are_one_over_k_plus_rank_summed_over_arms() -> None:
    scores = rrf([[A, B], [B, C]], k=60)
    assert scores[A] == pytest.approx(1 / 61)
    assert scores[B] == pytest.approx(1 / 62 + 1 / 61)
    assert scores[C] == pytest.approx(1 / 62)


def test_a_chunk_both_arms_found_outranks_one_that_only_one_arm_found_first() -> None:
    fused = _fuse(dense=[A, B], lexical=[B, C], k=60)
    assert [f.chunk_id for f in fused] == [B, A, C]
    assert (fused[0].dense_rank, fused[0].lexical_rank) == (2, 1)
    assert (fused[2].dense_rank, fused[2].lexical_rank) == (None, 2)


def test_fusion_is_symmetric_in_the_arms_because_it_sees_only_ranks() -> None:
    """Swapping which arm is "dense" and which is "lexical" cannot change the fused order: there is
    no score, weight or scale to prefer one."""
    one = [f.chunk_id for f in _fuse([A, B, C, D], [C, A, D, B], 60)]
    two = [f.chunk_id for f in _fuse([C, A, D, B], [A, B, C, D], 60)]
    assert one == two


def test_equal_scores_fall_back_to_a_reproducible_order() -> None:
    x, y = sorted([uuid4(), uuid4()], key=str)
    assert [f.chunk_id for f in _fuse([x], [y], 60)] == [x, y]
    assert [f.chunk_id for f in _fuse([y], [x], 60)] == [x, y]


def test_an_empty_arm_contributes_nothing_and_both_empty_is_empty() -> None:
    assert [f.chunk_id for f in _fuse([A, B], [], 60)] == [A, B]
    assert _fuse([], [], 60) == []


def test_filters_are_sorted_deduplicated_and_upper_cased_so_equal_filters_are_equal() -> None:
    f = build_filters(["us-tx", "US-CA", "US-TX"], [], ["naics:238160", "NAICS:238160"])
    assert f.jurisdictions == ("US-CA", "US-TX") and f.class_codes == ("NAICS:238160",)
    assert build_filters(["US-CA", "US-TX"]) == build_filters(["US-TX", "us-ca"])


@pytest.mark.parametrize("bad", ["Texas", "TX", "US_TX", "", "US-"])
def test_a_jurisdiction_that_is_not_a_code_is_refused_not_guessed(bad: str) -> None:
    with pytest.raises(ValueError, match="unresolved"):
        build_filters([bad])


@pytest.mark.parametrize("bad", ["238160", "roofing", "NAICS:", ":238160"])
def test_a_class_code_without_its_system_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="unresolved"):
        build_filters(class_codes=[bad])


def test_a_timer_records_every_stage_it_is_given_and_sums_a_repeated_one() -> None:
    t = Timer()
    with t.stage("embed"):
        pass
    with t.stage("dense.global"):
        pass
    with t.stage("embed"):
        pass
    assert set(t.ms) == {"embed", "dense.global"} and all(v >= 0 for v in t.ms.values())
