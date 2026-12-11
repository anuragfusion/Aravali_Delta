"""label_wrap: a wrapped class label is proved printed in ONE column by geometry (rule B5). In-memory
pages, fictitious words only (CLAUDE.md s.8). Lines are 10 points high, 12 apart; 6 points a char."""

import pytest

from core.config.settings import WrapGeometry
from core.enrichment.label_wrap import in_chunk_in_order, wrapped_occurrences, wrapped_reason
from core.models.blocks import BBox, Page, Word

pytestmark = pytest.mark.unit
RULES = WrapGeometry()


def w(text: str, x: float, y: float, width: float | None = None, rot: float = 0.0) -> Word:
    return Word(text, BBox(x, y - 5, x + (width or 6 * len(text)), y + 5), rot)


def page(*words: Word) -> Page:
    return Page(1, 600.0, 800.0, tuple(words), ())


def found(p: Page, label: str) -> bool:
    return bool(wrapped_occurrences(p, label, RULES))


def marked_item(*extra: Word) -> Page:
    """A marked item that wraps, and a second marked item below it (so the marker repeats)."""
    return page(w("• alpha beta", 10, 100), w("gamma", 10, 112), w("• delta", 10, 124), *extra)


def test_a_wrap_under_a_marked_item_is_found() -> None:
    p = marked_item()
    (occ,) = wrapped_occurrences(p, "alpha beta gamma", RULES)
    assert [b.cy for b in occ] == [100, 112]


def test_a_marked_next_line_is_a_new_item_never_a_wrap() -> None:
    p = page(w("• alpha beta", 10, 100), w("• gamma", 10, 112))
    assert not found(p, "alpha beta gamma")


def test_a_lone_leading_symbol_that_does_not_repeat_is_not_a_marker() -> None:
    # "& gamma delta" continues the label; "&" starts no other line of the column
    p = page(w("alpha beta", 10, 100, width=100), w("& gamma delta", 10, 112))
    assert found(p, "alpha beta gamma delta")


def test_a_tiny_lone_glyph_left_of_the_line_is_a_marker() -> None:
    plain = page(w("alpha beta", 20, 100), w("gamma", 20, 112))
    assert found(plain, "alpha beta gamma")
    with_glyph = page(w("alpha beta", 20, 100), w("gamma", 20, 112), w("•", 10, 112, width=4))
    assert not found(with_glyph, "alpha beta gamma")


def test_an_unmarked_column_wraps_only_when_the_next_word_would_not_fit() -> None:
    longest = page(w("alpha beta", 10, 100, width=100), w("gamma", 10, 112))
    assert found(longest, "alpha beta gamma")  # no room for "gamma" on the first line
    roomy = page(
        w("alpha beta", 10, 100, width=60),
        w("gamma", 10, 112),
        w("long long long long", 10, 124, width=200),
    )
    assert not found(roomy, "alpha beta gamma")  # "gamma" would have fit: a new item


def test_an_unmarked_short_line_followed_by_another_item_is_not_a_wrap() -> None:
    p = page(
        w("shop - alpha", 10, 100),
        w("shop - beta", 10, 112),
        w("a much longer line than the others", 10, 124),
    )
    assert found(p, "shop alpha")  # contiguous in one run
    assert not found(p, "shop alpha shop beta")


def test_a_jump_from_the_middle_of_a_run_is_never_a_wrap() -> None:
    p = page(w("alpha beta", 10, 100), w("gamma", 70, 100))
    assert not found(p, "alpha gamma")
    assert found(p, "beta gamma")  # from the LAST token of a run, same line, within the gap


def test_other_column_words_between_the_lines_do_not_break_a_wrap() -> None:
    p = marked_item(w("other column", 300, 106), w("more", 300, 118))
    assert found(p, "alpha beta gamma")


def test_swapped_or_inserted_words_are_not_found() -> None:
    p = marked_item()
    assert not found(p, "alpha zeta beta gamma")  # inserted
    assert not found(p, "alpha gamma beta")  # swapped
    assert not found(p, "alpha beta delta")  # a different item


def test_a_line_beyond_the_gap_is_not_a_wrap() -> None:
    below = page(w("• alpha beta", 10, 100), w("gamma", 10, 140), w("• delta", 10, 160))
    assert not found(below, "alpha beta gamma")
    right = page(w("alpha beta", 10, 100), w("gamma", 200, 100))
    assert not found(right, "alpha beta gamma")


def test_a_rotated_word_is_never_part_of_a_wrap() -> None:
    p = page(w("• alpha beta", 10, 100), w("gamma", 10, 112, rot=90.0), w("• delta", 10, 124))
    assert not found(p, "alpha beta gamma")


def test_in_chunk_in_order_needs_every_word_in_order() -> None:
    assert in_chunk_in_order("alpha beta gamma", "alpha x beta y gamma")
    assert not in_chunk_in_order("alpha beta gamma", "alpha gamma beta")
    assert not in_chunk_in_order("alpha beta gamma", "alpha beta")
    assert not in_chunk_in_order("", "alpha")


def test_no_rules_means_no_wrapped_match() -> None:
    p = marked_item()
    text = "alpha beta gamma"
    assert wrapped_reason(p, text, text, None) == "not_in_chunk"
    assert wrapped_reason(None, text, text, RULES) == "not_in_chunk"
    assert wrapped_reason(p, "alpha zeta", "alpha zeta", RULES) == "not_in_chunk"
    assert wrapped_reason(p, text, text, RULES) is None
    assert wrapped_reason(p, text, "alpha beta", RULES) == "label_split_across_chunks"
