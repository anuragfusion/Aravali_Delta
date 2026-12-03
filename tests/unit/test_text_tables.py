"""Tables whose cells are text: coloured glyphs, key symbols and letters (the AmTrust, CNA and biBERK
families). Abstract content only."""

import pytest

from core.chunking.document import analyse
from tests.unit.pdf_builders import GREEN, RED, doc, key_line, text_page

pytestmark = pytest.mark.unit

ROWS = ["Row 1", "Row 2", "Row 3", "Row 4"]
COLS = ["Column A", "Column B", "Column C"]
SQUARE = "■"
PUA = ""  # a private-use font glyph: means nothing as text, everything in the guide's key


def run(*pages):  # type: ignore[no-untyped-def]
    return analyse(doc(*pages))


def full(symbol: str) -> dict[tuple[int, int], str]:
    return {(r, c): symbol for r in range(4) for c in range(3)}


def by_cell(a):  # type: ignore[no-untyped-def]
    return {(s.row, s.col): s for _, ss in a.statements for s in ss}


# ---- coloured glyphs: the colour of the text is the appetite ----------------------------------


def test_a_coloured_glyph_is_a_mark_and_the_swatch_legend_gives_its_meaning() -> None:
    colours = {(r, c): GREEN for r in range(4) for c in range(3)} | {(1, 1): RED}
    p = text_page(
        1,
        ROWS,
        COLS,
        full(SQUARE),
        glyph_colours=colours,
        swatch_legend={GREEN: "Meaning one", RED: "Meaning two"},
    )
    cells = by_cell(run(p))
    assert (
        len(cells) == 12
        and cells[(1, 1)].meaning == "Meaning two"
        and cells[(0, 0)].meaning == "Meaning one"
    )
    assert cells[(1, 1)].row_label == "Row 2" and cells[(1, 1)].column_label == "Column B"


def test_an_uncoloured_glyph_is_not_a_mark_without_a_key() -> None:
    p = text_page(
        1, ROWS, COLS, full(SQUARE), swatch_legend={GREEN: "Meaning one", RED: "Meaning two"}
    )
    a = run(p)
    assert a.report.statements == 0 and "no_statements" in a.report.codes("warn")


# ---- a text key: letters or symbols defined in words -------------------------------------------


def test_a_key_line_of_pairs_defines_letters_and_cells_use_them() -> None:
    cells = {(r, c): "Y" for r in range(4) for c in range(3)} | {(2, 0): "N", (3, 2): "N/A"}
    key = [key_line("Key: Y=Yes N=No O=Maybe N/A=Not Applicable to Industry")]
    got = by_cell(run(text_page(1, ROWS, COLS, cells, key=key)))
    assert (
        got[(0, 0)].meaning == "Yes"
        and got[(2, 0)].meaning == "No"
        and got[(3, 2)].meaning == "Not Applicable to Industry"
    )
    assert len(got) == 12


def test_key_lines_that_start_with_their_symbol_define_symbols() -> None:
    key = [
        key_line(f"{PUA} Actively written - within appetite", 400),
        key_line("X Selectively or not written", 414),
    ]
    cells = full(PUA) | {(1, 2): "X"}
    got = by_cell(run(text_page(1, ROWS, COLS, cells, key=key)))
    assert (
        got[(0, 0)].meaning == "Actively written - within appetite"
        and got[(1, 2)].meaning == "Selectively or not written"
    )


def test_one_stray_line_is_not_a_key() -> None:
    a = run(
        text_page(1, ROWS, COLS, full("X"), key=[key_line("X marks the spot on the map today")])
    )
    assert a.report.statements == 0


def test_a_key_on_the_first_page_governs_the_next_pages() -> None:
    key = [key_line("Key: Y=Yes N=No")]
    first = text_page(1, ROWS, COLS, full("Y"), key=key)
    second = text_page(2, ROWS, COLS, full("N"))
    a = run(first, second)
    assert a.report.statements == 24 and not a.report.codes("error")
    assert "legend_from_other_page" in a.report.codes("info")
    assert {s.meaning for s in by_cell(analyse(doc(second, first))).values()} <= {"Yes", "No"}


def test_a_letter_not_in_the_key_is_reported_not_guessed() -> None:
    cells = full("Y") | {(1, 1): "Q"}
    a = run(text_page(1, ROWS, COLS, cells, key=[key_line("Key: Y=Yes N=No")]))
    assert (1, 1) not in by_cell(a)  # nothing invented for a symbol the key does not define
    msgs = [f.message for f in a.report.findings if f.code == "unaccounted_text"]
    assert msgs and "Q" in msgs[0]


def test_coloured_shapes_are_ignored_when_the_key_defines_symbols() -> None:
    from tests.unit.pdf_builders import square

    key = [key_line("Key: Y=Yes N=No")]
    p = text_page(1, ROWS, COLS, full("Y"), key=key)
    p = p.__class__(
        p.number,
        p.width,
        p.height,
        p.words,
        (
            *p.shapes,
            square(20, 20, RED),
            square(60, 20, RED),
            square(20, 60, RED),
            square(60, 60, RED),
        ),
        p.lines,
    )
    a = run(p)
    assert a.report.statements == 12 and "ignored_marks" in a.report.codes("info")


# ---- group headings and notes ------------------------------------------------------------------


def test_bold_group_headings_become_the_section_of_the_rows_below() -> None:
    key = [key_line("Key: Y=Yes N=No")]
    p = text_page(1, ROWS, COLS, full("Y"), key=key, headings={0: "FIRST GROUP", 2: "Sub group"})
    cells = by_cell(run(p))
    assert "FIRST GROUP" in cells[(0, 0)].text and "FIRST GROUP > Sub group" in cells[(2, 0)].text
    assert "Sub group" not in cells[(1, 0)].text


def test_a_notes_column_with_its_own_header_is_read_as_row_notes() -> None:
    key = [key_line("Key: Y=Yes N=No")]
    p = text_page(
        1,
        ROWS,
        COLS,
        full("Y"),
        key=key,
        notes={1: "Not eligible in some places"},
        notes_header="Guidelines",
    )
    got = by_cell(run(p))
    assert "Not eligible in some places" in got[(1, 0)].text and "Row note" not in got[(0, 0)].text


# ---- the report must not stay quiet when nothing was read ---------------------------------------


def test_a_document_with_text_and_no_statements_says_so() -> None:
    from core.models.blocks import Page
    from tests.unit.pdf_builders import word

    prose = tuple(word(f"sentence {i}", 60.0, 100.0 + 14 * i, 50.0) for i in range(8))
    a = analyse(doc(Page(1, 700.0, 800.0, prose, (), ())))
    assert a.report.statements == 0 and "no_statements" in a.report.codes("warn")
