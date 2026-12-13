"""The page index the combined reader points at (plan 2026-12-13): ids in reading order, drawn marks grouped
into one mark each, and a rotated page turned upright in code. Synthetic geometry, no carrier content."""

import pytest

from core.models.blocks import BBox, Page, Shape, Word
from core.parsing.page_index import index_page, render_index

pytestmark = pytest.mark.unit


def w(
    text: str, x: float, y: float, size: tuple[float, float] = (40.0, 10.0), rot: float = 0.0
) -> Word:
    return Word(text, BBox(x, y, x + size[0], y + size[1]), rotation=rot)


def s(x: float, y: float, wd: float, h: float, stroke: str | None = "777777") -> Shape:
    return Shape(BBox(x, y, x + wd, y + h), None, stroke)


def page(words: list[Word], shapes: list[Shape] = ()) -> Page:  # type: ignore[assignment]
    return Page(1, 600.0, 800.0, tuple(words), tuple(shapes))


def test_ids_follow_reading_order() -> None:
    idx = index_page(page([w("Second", 200, 100), w("First", 50, 101), w("Third", 50, 140)]))
    assert [r.text for r in idx.runs] == ["First", "Second", "Third"]
    assert [r.id for r in idx.runs] == ["T1", "T2", "T3"]


def test_touching_strokes_are_one_mark_and_large_shapes_are_not_marks() -> None:
    parts = [s(100, 100, 5, 9), s(104, 100, 5, 9)]  # two strokes of one drawn icon
    other = s(200, 100, 9, 9)
    background = Shape(BBox(0, 0, 500, 300), "eeeeee", None)
    idx = index_page(page([w("Row A", 20, 100)], [*parts, other, background]))
    assert len(idx.marks) == 2
    assert idx.marks[0].signature != idx.marks[1].signature  # different drawings
    assert idx.marks[0].box == BBox(100, 100, 109, 109)


def test_a_symbol_run_is_also_a_mark() -> None:
    idx = index_page(page([w("Row A", 20, 100), w("■", 120, 100, (8, 10))]))
    assert [m.signature for m in idx.marks] == ["glyph:■:None"]


def test_a_page_set_sideways_is_turned_upright() -> None:
    # every run at 90 degrees: the page is read turned a quarter counter-clockwise
    words = [w("Top", 500, 50, (10, 60), rot=90.0), w("Next", 480, 50, (10, 60), rot=90.0)]
    idx = index_page(page(words))
    assert idx.turned == 90.0
    assert (idx.width, idx.height) == (800.0, 600.0)
    top = next(r for r in idx.runs if r.text == "Top")
    assert top.box == BBox(50, 90, 110, 100)  # x' = y, y' = width - x
    assert [r.text for r in idx.runs] == ["Top", "Next"]


def test_a_few_rotated_headers_do_not_turn_the_page() -> None:
    words = [w(f"Row {i}", 20, 100 + 20 * i) for i in range(5)] + [w("Col", 200, 50, rot=-45.0)]
    idx = index_page(page(words))
    assert idx.turned == 0.0
    assert any(r.rotation == -45.0 for r in idx.runs)


def test_render_names_every_run_by_id_with_its_position() -> None:
    text = render_index(
        index_page(page([w("Alpha", 50, 100), Word("Beta", BBox(50, 120, 90, 130), bold=True)]))
    )
    assert "T1 50,100 h10 | Alpha" in text
    assert "T2 50,120 h10 b | Beta" in text


def test_short_strokes_that_join_into_a_rule_are_not_a_mark() -> None:
    rule = [s(300, 100 + 9 * i, 0.4, 9) for i in range(20)]  # a column rule drawn in pieces
    idx = index_page(page([w("Row A", 20, 100)], [*rule, s(100, 100, 9, 9)]))
    assert [m.box for m in idx.marks] == [BBox(100, 100, 109, 109)]
