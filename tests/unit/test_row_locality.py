"""status_in_row: a printed status counts only when it sits in the class's own row (same y-band),
outside the label's own words. In-memory pages, fictitious words only (CLAUDE.md s.8)."""

import pytest

from core.enrichment.row_locality import heading_above, status_in_row
from core.models.blocks import BBox, Page, Word

pytestmark = pytest.mark.unit
TOL = 3.0


def w(text: str, x: float, y: float) -> Word:
    return Word(text, BBox(x, y - 4, x + 20, y + 4))


def page(*words: Word) -> Page:
    return Page(1, 600.0, 800.0, tuple(words), ())


def test_a_status_in_the_label_row_counts() -> None:
    p = page(w("class-A", 10, 100), w("status-1", 200, 101), w("class-B", 10, 130))
    assert status_in_row(p, "class-A", "status-1", TOL)


def test_a_status_on_another_row_does_not_count() -> None:
    p = page(w("class-A", 10, 100), w("class-B", 10, 130), w("status-1", 200, 130))
    assert not status_in_row(p, "class-A", "status-1", TOL)


def test_a_label_that_wraps_over_two_lines_is_found() -> None:
    p = page(w("class-A", 10, 100), w("part-2", 10, 110), w("status-1", 200, 110))
    assert status_in_row(p, "class-A part-2", "status-1", TOL)


def test_a_status_inside_the_label_itself_does_not_count() -> None:
    p = page(w("class-A", 10, 100), w("status-1", 40, 100))
    assert not status_in_row(p, "class-A status-1", "status-1", TOL)


def test_a_symbol_status_is_matched_without_normalising_it_away() -> None:
    p = page(w("class-A", 10, 100), w("*", 200, 100), w("class-B", 10, 130), w("•", 200, 130))
    assert status_in_row(p, "class-A", "*", TOL)
    assert not status_in_row(
        p, "class-A", "•", TOL
    )  # a different symbol: never "empty equals empty"
    assert status_in_row(p, "class-B", "•", TOL)


def test_a_label_not_on_the_page_is_false() -> None:
    p = page(w("class-A", 10, 100), w("status-1", 200, 100))
    assert not status_in_row(p, "class-Z", "status-1", TOL)


def test_a_status_partly_inside_a_word_does_not_count() -> None:
    p = page(w("class-A", 10, 100), w("status-12", 200, 100))
    assert not status_in_row(p, "class-A", "status-1", TOL)


def test_heading_above_every_class_is_true() -> None:
    p = page(w("Head", 10, 50), w("class-A", 10, 100), w("class-B", 10, 130))
    assert heading_above(p, "Head", ["class-A", "class-B"])


def test_heading_below_one_class_is_false() -> None:
    p = page(w("class-A", 10, 40), w("Head", 10, 50), w("class-B", 10, 130))
    assert not heading_above(p, "Head", ["class-A", "class-B"])


def test_heading_with_several_occurrences_one_below_one_above_is_true() -> None:
    p = page(w("Head", 10, 10), w("class-A", 10, 100), w("Head", 10, 200))
    assert heading_above(p, "Head", ["class-A"])


def test_a_wrapped_two_line_heading_is_above_when_both_lines_are() -> None:
    p = page(w("Head", 10, 50), w("Two", 10, 60), w("class-A", 10, 100))
    assert heading_above(p, "Head Two", ["class-A"])
    q = page(w("Head", 10, 50), w("class-A", 10, 55), w("Two", 10, 60))
    assert not heading_above(q, "Head Two", ["class-A"])


def test_heading_above_needs_classes_and_a_printed_heading() -> None:
    p = page(w("Head", 10, 50), w("class-A", 10, 100))
    assert not heading_above(p, "Head", [])
    assert not heading_above(p, "Other", ["class-A"])
    assert not heading_above(p, "Head", ["class-Z"])


def test_a_wrapped_heading_above_wrapped_classes_is_above() -> None:
    from core.config.settings import WrapGeometry

    def run(text: str, y: float) -> Word:
        return Word(text, BBox(10, y - 5, 10 + 6 * len(text), y + 5))

    # two marked items whose labels wrap; other-column words sit between the lines
    p = page(
        run("• head one", 50),
        run("two", 62),
        run("• head three", 74),
        run("• alpha beta", 100),
        run("other", 106),
        run("gamma", 112),
        run("• delta", 124),
    )
    rules = WrapGeometry()
    assert not heading_above(p, "head one two", ["alpha beta gamma"])  # contiguous only: not found
    assert heading_above(p, "head one two", ["alpha beta gamma"], rules)
    assert not heading_above(p, "alpha beta gamma", ["head one two"], rules)
