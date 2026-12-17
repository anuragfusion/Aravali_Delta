"""A header printed once per table on a page that prints two tables (ADR 0058, layer C fix).

Each copy belongs to the table whose region it is in. A region is measured from the OTHER tables' placed,
verified rows only: it stops at another table's class-name column on the same rows (side by side), and
below another table above it (stacked). Synthetic geometry and fictitious labels, as in test_table_cells.
"""

import pytest

from core.chunking import grid
from core.chunking.tables_schema import ReadCell, ReadRow, ReadTable, TablesReading
from core.enrichment.table_cells import HEADER_FOUND_TWICE, text_keys
from core.models.blocks import Page, Word
from tests.unit.pdf_builders import word
from tests.unit.test_table_cells import TEXT_KEY_WORDS, YN, _check

pytestmark = pytest.mark.unit

FOUR = ["Row one", "Row two", "Row three", "Row four"]


def _table(*rows: tuple[str, str]) -> ReadTable:
    cells = [
        ReadRow(label=label, cells=[ReadCell(column="Column A", text=t, mark=None)])
        for label, t in rows
    ]
    return ReadTable(columns=["Column A"], rows=cells)


TWO_TABLES = TablesReading(
    tables=[
        _table(("Row one", "Y"), ("Row two", "N")),
        _table(("Row three", "Y"), ("Row four", "N")),
    ]
)
ALL_READ = {
    ("Row one", "Column A"): ("Yes", grid.OK),
    ("Row two", "Column A"): ("No", grid.OK),
    ("Row three", "Column A"): ("Yes", grid.OK),
    ("Row four", "Column A"): ("No", grid.OK),
}


def _cell(text: str, x: float, y: float) -> Word:
    return word(text, x, y + 1, 5.0, 8.0)


def _side_by_side() -> list[Word]:
    """Left table: labels at x 40, its header and cells at x 120. Right table: the same at x 240 / 320."""
    left = [word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0), word("Column A", 110, 70, 30.0),
            _cell("Y", 120, 100), _cell("N", 120, 120)]  # fmt: skip
    right = [word("Row three", 240, 100, 50.0), word("Row four", 240, 120, 50.0),
             word("Column A", 310, 70, 30.0), _cell("Y", 320, 100), _cell("N", 320, 120)]  # fmt: skip
    return left + right


def _stacked() -> list[Word]:
    """Upper table: header at y 70, rows at 100/120. Lower table: header at y 160, rows at 190/210."""
    upper = [word("Column A", 185, 70, 30.0), word("Row one", 40, 100, 50.0),
             word("Row two", 40, 120, 50.0), _cell("Y", 198, 100), _cell("N", 198, 120)]  # fmt: skip
    lower = [word("Column A", 185, 160, 30.0), word("Row three", 40, 190, 50.0),
             word("Row four", 40, 210, 50.0), _cell("Y", 198, 190), _cell("N", 198, 210)]  # fmt: skip
    return upper + lower


def _page(words: list[Word]) -> Page:
    return Page(1, 400.0, 600.0, tuple(words + TEXT_KEY_WORDS), ())


def test_two_tables_side_by_side_each_read_their_own_header() -> None:
    page = _page(_side_by_side())
    assert _check(page, TWO_TABLES, text=text_keys([page], YN), labels=FOUR) == ALL_READ


def test_two_tables_stacked_each_read_their_own_header() -> None:
    page = _page(_stacked())
    assert _check(page, TWO_TABLES, text=text_keys([page], YN), labels=FOUR) == ALL_READ


def test_a_table_whose_rows_are_not_verified_classes_fences_nothing() -> None:
    """The right table's labels are not verified classes, so it has no measured region: the left table
    still sees two copies of its header on one line and refuses it."""
    page = _page(_side_by_side())
    got = _check(page, TWO_TABLES, text=text_keys([page], YN), labels=["Row one", "Row two"])
    assert got[("Row one", None)] == (None, HEADER_FOUND_TWICE)


def test_a_table_below_fences_nothing_above_it() -> None:
    """Only a table ABOVE stops a region: the upper table still finds its header once."""
    page = _page(_stacked())
    got = _check(page, TWO_TABLES, text=text_keys([page], YN), labels=FOUR)
    assert got[("Row one", "Column A")] == ("Yes", grid.OK)
