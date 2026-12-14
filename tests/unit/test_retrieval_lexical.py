"""ADR 0058: the lexical arm searches the question's informative words, those that tell the searched
chunks apart. Pure: the selection rule and the statistics cache. Neutral words."""

import pytest

from core.retrieval.lexical import StatsCache, WordStats, informative

pytestmark = pytest.mark.unit
STATS = WordStats({"alpha": 50, "beta": 5, "gamma": 1, "delta": 0}, chunks=100)


def test_a_word_in_more_than_the_share_of_chunks_is_dropped() -> None:
    assert informative(["alpha", "beta", "gamma"], STATS, 0.05) == ["beta", "gamma"]


def test_the_share_is_inclusive() -> None:
    assert informative(["beta"], STATS, 0.05) == ["beta"]  # 5 of 100 is 5%: kept


def test_a_word_no_chunk_holds_is_dropped() -> None:
    assert informative(["delta", "omega"], STATS, 0.05) == []


def test_each_word_once_in_the_question_order() -> None:
    assert informative(["gamma", "beta", "gamma"], STATS, 0.05) == ["gamma", "beta"]


def test_a_word_that_is_not_plain_letters_and_digits_is_never_searched() -> None:
    stats = WordStats({"o'brien": 1, "u.s": 1, "x2": 1}, chunks=100)
    assert informative(["o'brien", "u.s", "x2"], stats, 0.05) == ["x2"]


def test_a_word_held_by_one_chunk_is_informative_however_small_the_scope() -> None:
    small = WordStats({"code": 1, "naic": 5}, chunks=5)  # 5% of 5 chunks is a quarter of one
    assert informative(["naic", "code"], small, 0.05) == ["code"]


def test_an_empty_scope_searches_nothing() -> None:
    assert informative(["alpha"], WordStats({}, chunks=0), 0.05) == []


def test_statistics_are_kept_for_their_time_then_read_again() -> None:
    now = [0.0]
    cache = StatsCache(ttl=60.0, clock=lambda: now[0])
    cache.put(("GLOBAL", "v1", None), STATS)
    assert cache.get(("GLOBAL", "v1", None)) is STATS
    assert cache.get(("GLOBAL", "v2", None)) is None  # another key
    now[0] = 61.0
    assert cache.get(("GLOBAL", "v1", None)) is None
