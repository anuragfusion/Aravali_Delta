"""Prose splits by size with overlap; a rule is never split. Neutral text only."""

import pytest

from core.chunking.split import rule_chunks, split_prose
from core.chunking.tokens import count_tokens

pytestmark = pytest.mark.unit


def words(n: int, tag: str = "w") -> str:
    return " ".join(f"{tag}{i}" for i in range(n))


def test_a_rule_of_700_tokens_is_not_split() -> None:
    rule = words(540)  # about 700 estimated tokens
    assert count_tokens(rule) > 512
    assert rule_chunks([rule, "short rule"]) == [rule, "short rule"]


def test_short_prose_stays_in_one_chunk() -> None:
    assert len(split_prose(["a b c", "d e f"], 512, 64)) == 1


def test_prose_is_cut_near_512_tokens_and_overlaps_by_about_64() -> None:
    paras = [words(100, f"p{i}x") for i in range(12)]  # ~130 tokens each
    chunks = split_prose(paras, 512, 64)
    assert len(chunks) >= 3
    assert all(count_tokens(c) <= 512 + 64 + 10 for c in chunks)  # the limit plus the overlap
    for a, b in zip(chunks, chunks[1:], strict=False):
        tail = " ".join(a.split()[-49:])  # 64 tokens is about 49 words
        assert b.startswith(tail)


def test_nothing_is_lost_between_chunks() -> None:
    paras = [words(100, f"p{i}x") for i in range(12)]
    joined = "\n".join(split_prose(paras, 512, 64))
    assert all(f"p{i}x99" in joined for i in range(12))


def test_a_single_paragraph_longer_than_the_limit_is_cut_on_words() -> None:
    chunks = split_prose([words(1000)], 512, 64)
    assert len(chunks) >= 2 and all(count_tokens(c) <= 512 + 64 + 10 for c in chunks)


def test_blank_rules_are_dropped_not_indexed() -> None:
    assert rule_chunks(["  ", "", "real rule"]) == ["real rule"]
