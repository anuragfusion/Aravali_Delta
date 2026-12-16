"""The tables reader's point check (ADR 0058, T2): each cell the model names is checked on the page at
the box measured from its placed row label and its column header.

Synthetic geometry, fictitious labels ("Row one"), headers ("Column A") and wordings ("Yes", "Meaning
one"). Nothing here is a claim about any carrier's document.
"""

import pytest
from PIL import Image, ImageDraw

from core.chunking import cell_match, grid
from core.chunking.page_key import PageKeys, document_keys
from core.chunking.render import PageImage
from core.chunking.tables_schema import ReadCell, ReadRow, ReadTable, TablesReading
from core.enrichment.grid_rows import CellConfig, CellMeaning
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.table_cells import (
    HEADER_FOUND_TWICE,
    HEADER_NOT_FOUND,
    NO_MARK_AT_CELL,
    REASONS,
    ROW_NOT_A_CLASS,
    TEXT_NOT_A_KEY,
    TEXT_NOT_AT_CELL,
    TextKeys,
    check_page,
    text_keys,
)
from core.models.blocks import Page, Shape, Word
from tests.unit.pdf_builders import square, word

pytestmark = pytest.mark.unit

RED, GREEN, BLUE = "d13239", "41ad49", "0058a4"
CFG = CellConfig(0.17, 0.02, None, 0.1)
LABELS = ["Row one", "Row two"]
HEAD: list[Word] = [word("Column A", 185, 70, 30.0), word("Column B", 225, 70, 30.0)]
ROWS: list[Word] = [word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0)]


def _page(*extra: Word, shapes: tuple[Shape, ...] = (), head: list[Word] | None = None) -> Page:
    words = (HEAD if head is None else head) + ROWS + list(extra)
    return Page(1, 400.0, 600.0, tuple(words), shapes)


def _at(text: str, row: int, col: int, colour: str | None = None) -> Word:
    """A short word printed at the centre of cell (row, col): rows at y 105/125, columns at x 200/240."""
    return word(text, 198 + 40 * col, 101 + 20 * row, 5.0, 8.0, colour=colour)


def _reading(
    *cells: tuple[str, str, str | None, str | None], cols: list[str] | None = None
) -> TablesReading:
    rows: dict[str, list[ReadCell]] = {}
    for label, column, text, mark in cells:
        rows.setdefault(label, []).append(ReadCell(column=column, text=text, mark=mark))
    table = ReadTable(
        columns=cols or ["Column A", "Column B"],
        rows=[ReadRow(label=label, cells=c) for label, c in rows.items()],
    )
    return TablesReading(tables=[table])


def _legend(mark: str | None, wording: str, hint: bool = False) -> LegendCandidate:
    return LegendCandidate(1, "legend", mark, hint, wording, wording)


TEXT_KEY_WORDS = [word("Y=Yes", 40, 300, 40.0), word("N: No", 120, 300, 40.0)]
YN = [_legend("Y", "Yes"), _legend("N", "No")]


NO_KEYS, NO_TEXT = PageKeys(), TextKeys()


def _check(page: Page, reading: TablesReading, keys: PageKeys = NO_KEYS, text: TextKeys = NO_TEXT,
           labels: list[str] = LABELS) -> dict[tuple[str, str | None], tuple[str | None, str]]:  # fmt: skip
    got = check_page(page, None, reading, labels, keys, text, CFG)
    return {(c.label, c.header): (c.wording, c.reason) for c in got}


def _cells(got: tuple[CellMeaning, ...]) -> dict[tuple[str, str | None], tuple[str | None, str]]:
    return {(c.label, c.header): (c.wording, c.reason) for c in got}


# --- text cells ----------------------------------------------------------------------------------


def test_text_cell_matches_a_text_key() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), _at("N", 0, 1), _at("Y", 1, 1))
    text = text_keys([page], YN)
    got = _check(page, _reading(("Row one", "Column A", "Y", None), ("Row one", "Column B", "N", None),
                                ("Row two", "Column B", "Y", None)), text=text)  # fmt: skip
    assert got == {
        ("Row one", "Column A"): ("Yes", grid.OK),
        ("Row one", "Column B"): ("No", grid.OK),
        ("Row two", "Column B"): ("Yes", grid.OK),
    }


def test_text_cell_not_printed_at_its_box_is_refused() -> None:
    """The model says "Y" for Row two / Column A; "Y" is printed only at Row one / Column A."""
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0))
    got = _check(page, _reading(("Row two", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row two", "Column A"): (None, TEXT_NOT_AT_CELL)}


def test_text_cell_with_no_text_key_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Q", 0, 0))
    got = _check(page, _reading(("Row one", "Column A", "Q", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): (None, TEXT_NOT_A_KEY)}


def test_coloured_letter_said_as_text_is_a_text_check() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0, colour=RED))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


# --- mark cells ----------------------------------------------------------------------------------


TOKEN_KEY = [word("•", 20, 300, 5.0, colour=RED), word("Meaning one", 30, 300, 70.0),
             word("•", 120, 300, 5.0, colour=GREEN), word("Meaning two", 130, 300, 70.0)]  # fmt: skip
NAMES = ["Meaning one", "Meaning two"]


def _token_page(*extra: Word, shapes: tuple[Shape, ...] = ()) -> Page:
    return _page(*TOKEN_KEY, _at("•", 0, 0, RED), _at("•", 0, 1, GREEN), _at("•", 1, 0, GREEN),
                 *extra, shapes=shapes)  # fmt: skip


MARKS = _reading(("Row one", "Column A", None, "red dot"), ("Row one", "Column B", None, "green dot"),
                 ("Row two", "Column A", None, "green dot"))  # fmt: skip
# option 1 (ADR 0058, owner 2026-12-17): a mark cell's value is its MEASURED mark group, which a person
# confirms; no legend geometry. A dot printed as text is the one symbol in the cell.
RED_DOT, GREEN_DOT = f"mark glyph u2022 {RED}", f"mark glyph u2022 {GREEN}"
MARKED = {
    ("Row one", "Column A"): (RED_DOT, grid.OK),
    ("Row one", "Column B"): (GREEN_DOT, grid.OK),
    ("Row two", "Column A"): (GREEN_DOT, grid.OK),
}


def test_mark_cells_get_one_group_per_measured_signature() -> None:
    assert _check(_token_page(), MARKS) == MARKED


def test_the_legend_keys_no_longer_decide_a_mark_cell() -> None:
    page = _token_page()
    assert _check(page, MARKS, keys=document_keys([(page, None)], NAMES)) == MARKED


def test_glyph_cells_group_by_glyph_and_colour() -> None:
    page = _page(_at("■", 0, 0, BLUE), _at("■", 0, 1, RED), _at("■", 1, 1, BLUE))
    reading = _reading(("Row one", "Column A", None, "blue"), ("Row one", "Column B", None, "red"),
                       ("Row two", "Column B", None, "blue"))  # fmt: skip
    blue, red = f"mark glyph u25a0 {BLUE}", f"mark glyph u25a0 {RED}"
    assert _check(page, reading) == {("Row one", "Column A"): (blue, grid.OK),
                                     ("Row one", "Column B"): (red, grid.OK),
                                     ("Row two", "Column B"): (blue, grid.OK)}  # fmt: skip


def _drawn(*inks: float) -> tuple[Page, PageImage]:
    """Drawn cells of one colour in Row one, Column A then B, filled to the given inks."""
    cells = [(square(200 + 40 * i, 105, BLUE, 16.0), ink) for i, ink in enumerate(inks)]
    im = Image.new("RGB", (400, 600), "white")
    draw = ImageDraw.Draw(im)
    for s, ink in cells:
        b = s.box
        draw.rectangle((b.x0, b.y0, b.x0 + round(b.w * ink) - 1, b.y1 - 1), fill="#" + BLUE)
    return _page(shapes=tuple(s for s, _ in cells)), PageImage(im, 400.0)


def _drawn_check(page: Page, img: PageImage, cols: int, cfg: CellConfig = CFG) -> dict:  # type: ignore[type-arg]
    cells = [("Row one", c, None, "blue square") for c in ("Column A", "Column B")[:cols]]
    return _cells(check_page(page, img, _reading(*cells), LABELS, NO_KEYS, NO_TEXT, cfg))


def test_drawn_cells_of_one_colour_are_told_apart_by_ink() -> None:
    page, img = _drawn(1.0, 0.45)
    got = _drawn_check(page, img, 2)
    full, part = got[("Row one", "Column A")][0], got[("Row one", "Column B")][0]
    assert (
        full == f"mark drawn {BLUE} ink 10"
        and part is not None
        and part.startswith(f"mark drawn {BLUE} ink ")
    )
    assert full != part


def test_a_drawn_cell_without_an_ink_step_is_unmeasurable() -> None:
    page, img = _drawn(1.0)
    got = _drawn_check(page, img, 1, CellConfig(0.17, 0.02, None, None))
    assert got == {("Row one", "Column A"): (None, cell_match.UNMEASURABLE)}


def test_a_drawn_cell_with_no_image_is_unmeasurable() -> None:
    page, _ = _drawn(1.0)
    got = _cells(check_page(page, None, _reading(("Row one", "Column A", None, "blue")), LABELS,
                            NO_KEYS, NO_TEXT, CFG))  # fmt: skip
    assert got == {("Row one", "Column A"): (None, cell_match.UNMEASURABLE)}


def test_logo_below_and_side_column_change_no_cell() -> None:
    """ADR 0058 cause 1: a coloured shape at the foot of the page and a side text column between the
    rows widened and split the mark-search table. At a measured point they are simply elsewhere."""
    logo = (square(200, 560, RED, 24.0), square(240, 560, GREEN, 24.0))
    side = [word("Side note", 320, 112, 60.0), word("more side text", 320, 132, 60.0)]
    page = _token_page(*side, shapes=logo)
    clean = _token_page()
    assert _check(page, MARKS) == _check(clean, MARKS) == MARKED


def test_two_marks_in_one_box_are_refused() -> None:
    page = _token_page(word("•", 205, 101, 5.0, 8.0, colour=RED))
    keys = document_keys([(page, None)], NAMES)
    got = _check(page, MARKS, keys=keys)
    assert got[("Row one", "Column A")] == (None, grid.TWO_MARKS)


def test_two_symbols_printed_in_one_box_are_refused_without_any_key() -> None:
    page = _token_page(word("•", 205, 101, 5.0, 8.0, colour=RED))
    assert _check(page, MARKS)[("Row one", "Column A")] == (None, grid.TWO_MARKS)


def test_a_letter_in_a_cell_the_model_called_a_mark_is_not_a_mark() -> None:
    page = _page(_at("Y", 0, 0), _at("■", 1, 1, BLUE))
    reading = _reading(("Row one", "Column A", None, "dot"), ("Row two", "Column B", None, "blue"))
    assert _check(page, reading)[("Row one", "Column A")] == (None, NO_MARK_AT_CELL)


def test_no_mark_in_the_box_is_refused() -> None:
    page = _token_page()
    keys = document_keys([(page, None)], NAMES)
    got = _check(page, _reading(("Row two", "Column B", None, "green dot")), keys=keys)
    assert got == {("Row two", "Column B"): (None, NO_MARK_AT_CELL)}


def test_the_model_mark_description_is_never_used() -> None:
    page = _token_page()
    keys = document_keys([(page, None)], NAMES)
    a = _reading(("Row one", "Column A", None, "red dot"), ("Row two", "Column A", None, "red dot"))
    b = _reading(
        ("Row one", "Column A", None, "Meaning two"), ("Row two", "Column A", None, "blue")
    )
    assert _check(page, a, keys=keys) == _check(page, b, keys=keys)
    assert _check(page, a, keys=keys)[("Row two", "Column A")] == (GREEN_DOT, grid.OK)


def test_cell_evidence_names_the_boxes_and_the_signature() -> None:
    page = _token_page()
    keys = document_keys([(page, None)], NAMES)
    got = check_page(page, None, _reading(("Row one", "Column A", None, "x")), LABELS, keys,
                     TextKeys(), CFG)  # fmt: skip
    ev = dict(got[0].evidence)
    assert ev["cell_signature"] == f"•|{RED}|"
    assert {"cell_box", "label_box", "header_box"} <= ev.keys()


# --- headers and rows ----------------------------------------------------------------------------


def test_header_not_found_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0))
    reading = _reading(("Row one", "Column Z", "Y", None), cols=["Column Z"])
    got = _check(page, reading, text=text_keys([page], YN))
    assert got == {("Row one", None): (None, HEADER_NOT_FOUND)}


def test_header_found_twice_is_refused() -> None:
    # both copies on the header row's line: nothing measured says which is the column (T5, 2026-12-16:
    # a copy on another line, e.g. a title, is settled by the header row; see the next test)
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), word("Column A", 300, 70, 30.0))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", None): (None, HEADER_FOUND_TWICE)}


TITLE = [word("Guide", 150, 20, 30.0), word("(Column A)", 185, 20, 50.0)]  # its own run, as parsed


def test_a_header_also_printed_in_a_title_is_the_copy_on_the_header_row() -> None:
    """A page title naming the column ("Guide (Column A)") is not the header: the copy on the line of
    the table's other headers is."""
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), *TITLE)
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


def test_a_header_found_twice_with_no_other_header_to_settle_it_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), *TITLE)
    reading = _reading(("Row one", "Column A", "Y", None), cols=["Column A"])
    got = _check(page, reading, text=text_keys([page], YN))
    assert got == {("Row one", None): (None, HEADER_FOUND_TWICE)}


def test_header_below_the_table_is_not_its_header() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), word("Column A", 300, 200, 30.0))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


def test_header_printed_over_two_lines() -> None:
    head = [word("Column", 185, 58, 30.0), word("A", 195, 70, 8.0), HEAD[1]]
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), head=head)
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


def test_row_label_that_is_not_a_verified_class_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 1, 0))
    got = _check(page, _reading(("Row two", "Column A", "Y", None)), text=text_keys([page], YN),
                 labels=["Row one"])  # fmt: skip
    assert got == {("Row two", None): (None, ROW_NOT_A_CLASS)}


def test_row_label_printed_twice_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), word("Row one", 40, 400, 50.0))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", None): (None, grid.LABEL_FOUND_TWICE)}


def test_row_label_not_printed_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0))
    got = _check(page, _reading(("Row three", "Column A", "Y", None)), text=text_keys([page], YN),
                 labels=[*LABELS, "Row three"])  # fmt: skip
    assert got == {("Row three", None): (None, grid.LABEL_NOT_PLACED)}


ROW3 = [*LABELS, "Row three"]


def _row3(*words: Word) -> dict[tuple[str, str | None], tuple[str | None, str]]:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 2, 0), *words)
    return _check(page, _reading(("Row three", "Column A", "Y", None)), text=text_keys([page], YN),
                  labels=ROW3)  # fmt: skip


def test_a_row_label_printed_as_several_runs_on_one_line_is_placed() -> None:
    """The parser may split a label into runs ("Row", "three"); joined, they equal it exactly."""
    got = _row3(word("Row", 40, 140, 20.0), word("three", 63, 140, 25.0))
    assert got == {("Row three", "Column A"): ("Yes", grid.OK)}


def test_a_label_joined_from_runs_must_end_its_line() -> None:
    got = _row3(
        word("Row", 40, 140, 20.0), word("three", 63, 140, 25.0), word("more", 91, 140, 22.0)
    )
    assert got == {("Row three", None): (None, grid.LABEL_NOT_PLACED)}


def test_a_label_joined_from_runs_must_start_its_line() -> None:
    got = _row3(
        word("Old", 20, 140, 17.0), word("Row", 40, 140, 20.0), word("three", 63, 140, 25.0)
    )
    assert got == {("Row three", None): (None, grid.LABEL_NOT_PLACED)}


def test_a_label_joined_from_runs_printed_twice_is_refused() -> None:
    got = _row3(word("Row", 40, 140, 20.0), word("three", 63, 140, 25.0),
                word("Row", 40, 400, 20.0), word("three", 63, 400, 25.0))  # fmt: skip
    assert got == {("Row three", None): (None, grid.LABEL_FOUND_TWICE)}


def test_empty_reading_gives_no_cells() -> None:
    assert check_page(_page(), None, TablesReading(), LABELS, PageKeys(), TextKeys(), CFG) == ()


def test_reasons_are_exported_once() -> None:
    assert len(REASONS) == len(set(REASONS))
    assert {HEADER_NOT_FOUND, HEADER_FOUND_TWICE, ROW_NOT_A_CLASS, TEXT_NOT_AT_CELL, TEXT_NOT_A_KEY,
            NO_MARK_AT_CELL} <= set(REASONS)  # fmt: skip
    assert not set(REASONS) & set(cell_match.REASONS)
