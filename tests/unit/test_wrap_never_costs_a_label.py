"""Turning the wrapped-label rule on may only ADD verified labels, never remove one (ADR 0055 B5, owner
ruling 2026-12-16 after the 79-document measurement: 7 documents lost content with the rule on).

Cause: a label printed once in ONE run counted as wrapped in `wrapped_reason`, which said
`label_split_across_chunks` instead of `not_in_chunk`, and the page-text fallback (which runs only for
`not_in_chunk`) never ran. A label in one run does not wrap. Fictitious words only."""

import pytest

from core.chunking.grid import place_labels
from core.config.settings import WrapGeometry
from core.enrichment.label_wrap import NOT_IN_CHUNK, wrapped_occurrences, wrapped_reason
from core.enrichment.sections_rows import PageGeometry, page_context, rows_from_reading
from core.models.blocks import BBox, Page, Word
from tests.unit.test_sections_page_located import CTX, PROSE, SWALLOWED, _page, _w, reading

pytestmark = pytest.mark.unit
RULES = WrapGeometry()


def w(text: str, x: float, y: float, width: float | None = None) -> Word:
    return Word(text, BBox(x, y - 5, x + (width or 6 * len(text)), y + 5))


def page(*words: Word) -> Page:
    return Page(1, 600.0, 800.0, tuple(words), ())


def test_wrapped_occurrences_still_returns_a_one_run_label_for_grid_placement() -> None:
    """The existing contract (test_label_wrap: "contiguous in one run"): grid placement relies on it."""
    assert len(wrapped_occurrences(page(w("alpha beta", 10, 100)), "alpha beta", RULES)) == 1


def test_a_label_inside_a_longer_run_is_not_wrapped_for_the_reason() -> None:
    p = page(w("alpha beta gamma", 10, 100))
    for label in ("beta gamma", "alpha beta"):
        assert wrapped_reason(p, label, "other words only", RULES) == NOT_IN_CHUNK


def test_a_one_run_label_is_not_in_chunk_so_the_page_fallback_still_runs() -> None:
    p = page(w("alpha beta", 10, 100))
    assert wrapped_reason(p, "alpha beta", "other words only", RULES) == NOT_IN_CHUNK


def test_a_truly_wrapped_label_is_still_a_wrapped_occurrence() -> None:
    p = page(w("• alpha beta", 10, 100), w("gamma", 10, 112), w("• delta", 10, 124))
    (occ,) = wrapped_occurrences(p, "alpha beta gamma", RULES)
    assert len(occ) == 2
    assert wrapped_reason(p, "alpha beta gamma", "alpha beta gamma", RULES) is None


@pytest.mark.parametrize("rules", [None, RULES])
def test_place_labels_places_a_one_run_label_the_same_with_the_rule_on_and_off(
    rules: WrapGeometry | None,
) -> None:
    once = page(w("Alpha", 10, 100), w("Beta", 10, 112))
    assert set(place_labels(once, ["Alpha", "Beta"], rules).boxes) == {"Alpha", "Beta"}
    twice = page(w("Alpha", 10, 100), w("Alpha", 300, 100))
    assert "Alpha" not in place_labels(twice, ["Alpha"], rules).boxes
    assert "Alpha" in place_labels(twice, ["Alpha"], rules).refused


def test_place_labels_still_places_a_wrapped_label_once_with_the_rule_on() -> None:
    p = page(w("• alpha beta", 10, 100), w("gamma", 10, 112), w("• delta", 10, 124))
    assert "alpha beta gamma" in place_labels(p, ["alpha beta gamma"], RULES).boxes
    assert "alpha beta gamma" not in place_labels(p, ["alpha beta gamma"], None).boxes


def _verified(wrap: WrapGeometry | None, pg: Page) -> tuple[str, ...]:
    ctx = page_context(CTX, pg, [SWALLOWED, PROSE])
    out = rows_from_reading(reading(), SWALLOWED, {}, ctx, PageGeometry(pg, 3.0, wrap))
    return out.page_located


def test_a_page_located_class_is_still_page_located_with_the_rule_on() -> None:
    """The measured failure: the same classes page_located with the rule off must be with it on."""
    off = _verified(None, _page())
    assert off == ("Class Q", "Class R")
    assert _verified(RULES, _page()) == off


def test_printed_twice_and_inside_a_longer_run_stay_refused_with_the_rule_on() -> None:
    twice = _page(*_page().words, _w("Class Q", 30, x=300))
    inside = _page(_w("Widget Line", 10), _w("Class Q and more", 30), _w("Class R", 50))
    for pg in (twice, inside):
        assert "Class Q" not in _verified(RULES, pg)
