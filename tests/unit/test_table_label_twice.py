"""A row label printed twice on a page (ADR 0058 fix C): the copy whose line holds the model's cells.

Synthetic geometry and fictitious labels, as in test_table_cells (moved here for the 400-line cap).
"""

import pytest

from core.chunking import grid
from core.chunking.page_key import Key, PageKeys
from core.chunking.signature import Signature
from core.enrichment.table_cells import text_keys
from tests.unit.pdf_builders import word
from tests.unit.test_table_cells import BLUE, TEXT_KEY_WORDS, YN, _at, _check, _page, _reading

pytestmark = pytest.mark.unit


# --- a label printed twice: the copy whose line holds the cells --------------------------------------
# a second row is placed, so the headers are found above the table (as in any real table)
ONE_Y = (("Row one", "Column A", "Y", None), ("Row two", "Column B", "N", None))
TWO_N = _at("N", 1, 1)
COPY = word("Row one", 40, 300, 50.0)  # the same label again, e.g. a heading over its group
ROW_TWO_OK = {("Row two", "Column B"): ("No", grid.OK)}


def test_a_label_printed_twice_is_the_copy_whose_line_holds_its_cells() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), TWO_N, COPY)
    got = _check(page, _reading(*ONE_Y), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK), **ROW_TWO_OK}


def test_a_label_printed_twice_with_both_lines_holding_its_cells_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), TWO_N, COPY, word("Y", 198, 301, 5.0, 8.0))
    got = _check(page, _reading(*ONE_Y), text=text_keys([page], YN))
    assert got == {("Row one", None): (None, grid.LABEL_FOUND_TWICE), **ROW_TWO_OK}


def test_a_label_printed_twice_with_neither_line_holding_its_cells_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, TWO_N, COPY)
    got = _check(page, _reading(*ONE_Y), text=text_keys([page], YN))
    assert got == {("Row one", None): (None, grid.LABEL_FOUND_TWICE), **ROW_TWO_OK}


def test_a_copy_whose_line_prints_other_text_in_the_column_does_not_hold() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), TWO_N, COPY, word("N", 198, 301, 5.0, 8.0))
    got = _check(page, _reading(*ONE_Y), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK), **ROW_TWO_OK}


def test_a_label_printed_twice_is_settled_by_a_mark_cell_too() -> None:
    keys = PageKeys((Key("Meaning one", Signature(None, BLUE, 1.0), "swatch"),))
    page = _page(_at("■", 0, 0, BLUE), _at("■", 1, 1, BLUE), COPY)
    reading = _reading(("Row one", "Column A", None, "blue"), ("Row two", "Column B", None, "blue"))
    got = _check(page, reading, keys=keys)
    blue = f"mark glyph u25a0 {BLUE}"
    assert got == {("Row one", "Column A"): (blue, grid.OK),
                   ("Row two", "Column B"): (blue, grid.OK)}  # fmt: skip
