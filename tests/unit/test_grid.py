"""Where each verified class's cells are, and the column header each sits under (ADR 0055, P4b B3).

Synthetic geometry with fictitious labels ("Row one") and headers ("Column A"); nothing here is a claim
about a carrier. Rows are 20 pt apart, label words 10 pt high at x=40; mark columns at x=200 and 240.
"""

from core.chunking.grid import (
    EMPTY,
    LABEL_FOUND_TWICE,
    LABEL_NOT_PLACED,
    NO_HEADER,
    OK,
    OUTSIDE_BAND,
    TWO_MARKS,
    GridCell,
    grid_cells,
    place_labels,
)
from core.config.settings import WrapGeometry
from core.models.blocks import BBox, Page, Word
from core.models.tables import Mark
from tests.unit.pdf_builders import square, word

BLUE = "0058a4"
COLS = (200.0, 240.0)


def _mark(cx: float, cy: float) -> Mark:
    return Mark(square(cx, cy, BLUE, 7.0).box, BLUE, 1)


def _labels(names: list[str], y0: float) -> list[Word]:
    return [word(n, 40, y0 + 20 * i, 50.0) for i, n in enumerate(names)]


def _headers(names: list[str], y: float) -> list[Word]:
    return [word(n, cx - 15, y, 30.0) for n, cx in zip(names, COLS, strict=True)]


def _grid(
    words: list[Word], labels: list[str], marks: list[Mark]
) -> dict[tuple[str, str | None], GridCell]:
    page = Page(1, 400.0, 600.0, tuple(words), ())
    cells = grid_cells(page, place_labels(page, labels, None), marks)
    return {(c.label, c.header): c for c in cells}


def test_two_marks_in_cell_is_unknown() -> None:
    names = ["Row one", "Row two"]
    words = _headers(["Column A", "Column B"], 80) + _labels(names, 100)
    marks = [_mark(x, 105 + 20 * r) for x in COLS for r in range(2)] + [_mark(240, 108)]
    got = _grid(words, names, marks)
    assert got[("Row one", "Column B")].reason == TWO_MARKS
    assert got[("Row one", "Column B")].mark is None
    assert got[("Row one", "Column A")].reason == OK
    assert got[("Row two", "Column B")].reason == OK


def test_mark_outside_label_pitch_band_is_unknown() -> None:
    """Row two is printed but not given: its mark lies in Row three's band (midpoints to the placed
    neighbours) but farther than half the mark-row pitch from Row three's label, so it is not Row three's."""
    words = _headers(["Column A", "Column B"], 80) + _labels(
        ["Row one", "Row two", "Row three"], 100
    )
    marks = [_mark(200, cy) for cy in (105, 125, 145)] + [_mark(240, 105), _mark(240, 125)]
    got = _grid(words, ["Row one", "Row three"], marks)
    assert got[("Row three", "Column B")].reason == OUTSIDE_BAND
    assert got[("Row three", "Column A")].reason == TWO_MARKS  # its own mark and Row two's
    assert got[("Row one", "Column B")].reason == OK


def test_header_is_text_layer_words_only() -> None:
    """The header is the words printed above the column, joined top to bottom; a column with nothing
    printed above it has no header, and a line spanning both columns is no column's header."""
    names = ["Row one", "Row two"]
    words = (
        [word("A title over every column", 150, 40, 120.0)]
        + [word("Column", 185, 66, 30.0), word("A part", 185, 78, 30.0)]
        + _labels(names, 100)
    )
    marks = [_mark(x, 105 + 20 * r) for x in COLS for r in range(2)]
    got = _grid(words, names, marks)
    assert got[("Row one", "Column A part")].reason == OK
    assert got[("Row one", None)].reason == NO_HEADER
    assert got[("Row one", None)].mark is not None
    assert {c.header for c in got.values()} == {"Column A part", None}


def test_header_per_table_block() -> None:
    """Two tables stacked in one label column, each under its own (different) header line."""
    top = ["Row one", "Row two"]
    low = ["Row three", "Row four"]
    words = (
        _headers(["Column A", "Column B"], 80)
        + _labels(top, 100)
        + _headers(["Column C", "Column D"], 200)
        + _labels(low, 220)
    )
    marks = [_mark(x, y + 5 + 20 * r) for x in COLS for y in (100, 220) for r in range(2)]
    got = _grid(words, top + low, marks)
    assert {k for k, c in got.items() if c.reason == OK} == {
        ("Row one", "Column A"),
        ("Row one", "Column B"),
        ("Row two", "Column A"),
        ("Row two", "Column B"),
        ("Row three", "Column C"),
        ("Row three", "Column D"),
        ("Row four", "Column C"),
        ("Row four", "Column D"),
    }


def test_a_label_found_twice_is_not_placed() -> None:
    words = _labels(["Row one", "Row two", "Row one"], 100) + [
        word("Row five and more", 40, 160, 80.0)
    ]
    page = Page(1, 400.0, 600.0, tuple(words), ())
    got = place_labels(page, ["Row one", "Row two", "Row five", "Row nine"], None)
    assert got.boxes == {"Row two": BBox(40, 120, 90, 130)}
    assert got.refused == {
        "Row one": LABEL_FOUND_TWICE,
        "Row five": LABEL_NOT_PLACED,  # inside a longer run: not a whole-word run
        "Row nine": LABEL_NOT_PLACED,
    }
    cells = grid_cells(page, got, [_mark(200, 125)])
    assert GridCell("Row one", None, None, LABEL_FOUND_TWICE) in cells


def test_stacked_label_words_place_with_wrap_geometry() -> None:
    """A label printed over two lines of one column places only with the wrap rule; its box is both."""
    words = [
        word("Row one wrapped", 40, 100, 60.0),
        word("onto two", 40, 110, 35.0),
        word("A wider row label", 40, 140, 75.0),  # the column's right edge
    ]
    page = Page(1, 400.0, 600.0, tuple(words), ())
    label = "Row one wrapped onto two"
    assert place_labels(page, [label], None).refused == {label: LABEL_NOT_PLACED}
    got = place_labels(page, [label, "Row one"], WrapGeometry())
    assert got.boxes == {label: BBox(40, 100, 100, 120)}
    assert got.refused == {"Row one": LABEL_NOT_PLACED}


def test_empty_cell_is_reported_empty() -> None:
    names = ["Row one", "Row two"]
    words = _headers(["Column A", "Column B"], 80) + _labels(names, 100)
    marks = [_mark(200, 105), _mark(200, 125), _mark(240, 105)]
    got = _grid(words, names, marks)
    assert got[("Row two", "Column B")] == GridCell("Row two", "Column B", None, EMPTY)
    assert got[("Row two", "Column A")].reason == OK
