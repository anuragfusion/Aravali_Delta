"""status_in_row: a printed status counts only when it sits in the class's own row (same y-band),
outside the label's own words. In-memory pages, fictitious words only (CLAUDE.md s.8)."""

import pytest

from core.enrichment.row_locality import status_in_row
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
