"""A cell that prints a word beside its mark is not read (owner ruling, ADR 0065): the word may change
what the mark means, so the cell gives no statement, its printed words go into the row's note, and
the table is still read. Abstract content only."""

from dataclasses import replace

import pytest

from core.chunking.document import analyse
from tests.unit.pdf_builders import COL_DX, COL_X0, ROW_DY, ROW_Y0, doc, text_page, word
from tests.unit.test_bullet_key import KEY, NA_LINE, all_cells, bullets, by_cell

pytestmark = pytest.mark.unit

ROWS = ["Row 1", "Row 2", "Row 3", "Row 4"]
COLS = ["Column A", "Column B", "Column C"]


def _page_with_extra_word(cell: tuple[int, int], text: str):  # type: ignore[no-untyped-def]
    colours = all_cells()
    cells = bullets(colours) | {cell: "NA"}
    p = text_page(1, ROWS, COLS, cells, glyph_colours=colours, key=[*KEY, NA_LINE])
    r, c = cell
    cx, cy = COL_X0 + COL_DX * c, ROW_Y0 + ROW_DY * r
    return replace(p, words=(*p.words, word(text, cx - 8, cy + 6, 16.0, 8.0)))


def test_a_cell_with_another_word_gives_no_statement_and_the_table_is_still_read() -> None:
    a = analyse(doc(_page_with_extra_word((1, 2), "Other")))
    m = a.matrices[0]
    got = by_cell(a)
    assert not m.is_quarantined and len(got) == 11 and (1, 2) not in got
    assert m.unread == ((1, 2),)
    assert "cell_text_unread" in a.report.codes("warn")


def test_the_unread_cells_words_are_kept_as_the_rows_note() -> None:
    a = analyse(doc(_page_with_extra_word((1, 2), "Other")))
    m = a.matrices[0]
    assert m.rows[1].note == "Column C: NA Other"
    texts = [s.text for _, ss in a.statements for s in ss if s.row == 1]
    assert texts and all("Row note: Column C: NA Other" in t for t in texts)


def test_a_cell_holding_only_its_mark_is_read() -> None:
    colours = all_cells()
    cells = bullets(colours) | {(1, 2): "NA"}
    p = text_page(1, ROWS, COLS, cells, glyph_colours=colours, key=[*KEY, NA_LINE])
    a = analyse(doc(p))
    assert a.matrices[0].unread == () and len(by_cell(a)) == 12


def _ruled(p):  # type: ignore[no-untyped-def]
    """Rules between the rows, across the labels and the marks, as a ruled guide draws them."""
    from core.models.blocks import Line

    ys = [ROW_Y0 + ROW_DY * r - ROW_DY / 2 for r in range(len(ROWS) + 1)]
    return replace(p, lines=tuple(Line(50.0, y, COL_X0 + COL_DX * len(COLS), y) for y in ys))


def test_a_mark_off_its_rows_centre_in_a_two_line_cell_stays_in_its_ruled_row() -> None:
    """'NA' over another word: the cell prints two lines, so its mark sits above the row's centre. In a
    ruled table the rules say which row it is in (ADR 0065), and the cell is then not read."""
    colours = all_cells()
    cells = bullets(colours)
    del cells[(1, 2)]
    p = text_page(1, ROWS, COLS, cells, glyph_colours=colours, key=[*KEY, NA_LINE])
    cx, cy = COL_X0 + COL_DX * 2, ROW_Y0 + ROW_DY * 1
    p = replace(
        p,
        words=(
            *p.words,
            word("NA", cx - 6, cy - 11, 12.0, 9.0),
            word("Other", cx - 8, cy + 1, 16.0, 9.0),
        ),
    )
    a = analyse(doc(_ruled(p)))
    m = a.matrices[0]
    assert not m.is_quarantined and len(m.rows) == 4 and m.unread == ((1, 2),)
    assert len(by_cell(a)) == 11


def test_rows_below_the_last_rule_are_never_merged() -> None:
    """A band with no lower rule has no edge: two sparse rows under the last rule stay two rows."""
    from core.chunking.rows import merge_ruled
    from core.models.blocks import BBox
    from core.models.tables import Mark

    def mark(cx: float, cy: float) -> Mark:
        return Mark(BBox(cx - 3, cy - 3, cx + 3, cy + 3), "aa0000", 1)

    cells = {
        (0, 0): [mark(10, 10)],
        (1, 1): [mark(20, 30)],
        (2, 0): [mark(10, 60)],
        (3, 1): [mark(20, 70)],
    }
    rows, merged = merge_ruled([10.0, 30.0, 60.0, 70.0], cells, [0.0, 50.0])
    # rows 0 and 1 share the band between the two rules and no column: one row; rows 2 and 3 are
    # below the last rule, where a band has no edge: they stay apart
    assert rows == [10.0, 60.0, 70.0]
    assert set(merged) == {(0, 0), (0, 1), (1, 0), (2, 1)}
