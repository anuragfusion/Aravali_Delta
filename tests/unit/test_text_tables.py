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


# ---- a side panel is not a notes column (real: AmTrust and Chubb's marketing panels) -------------


def ruled(p, end_x: float):  # type: ignore[no-untyped-def]
    """The page with a rule under every row, ending at `end_x`."""
    from dataclasses import replace

    from core.models.blocks import Line
    from tests.unit.pdf_builders import LABEL_X, ROW_DY, ROW_Y0

    lines = tuple(
        Line(LABEL_X - 5, ROW_Y0 + ROW_DY * r + ROW_DY / 2, end_x, ROW_Y0 + ROW_DY * r + ROW_DY / 2)
        for r in range(len(ROWS))
    )
    return replace(p, lines=lines)


def panel(p):  # type: ignore[no-untyped-def]
    """A marketing panel beside the table: a heading at header height and bullets that do not line
    up with the rows. Its text is never about a row."""
    from dataclasses import replace

    from tests.unit.pdf_builders import COL_DX, COL_X0, ROW_Y0, word

    x = COL_X0 + COL_DX * len(COLS) + 40
    extra = (
        word("Enjoy the backing of a leading insurer", x, ROW_Y0 - 38, 150.0),
        word("Competitive rates and a digital platform", x, ROW_Y0 + 5, 150.0),
        word("Quotes in about four minutes", x, ROW_Y0 + 47, 150.0),
    )
    return replace(p, words=(*p.words, *extra))


def test_a_side_panel_whose_rules_stop_at_the_marks_is_not_read_as_row_notes() -> None:
    from core.chunking.chunk import ChunkConfig, chunk_document
    from tests.unit.pdf_builders import COL_DX, COL_X0

    key = [key_line("Key: Y=Yes N=No")]
    p = panel(ruled(text_page(1, ROWS, COLS, full("Y"), key=key), COL_X0 + COL_DX * len(COLS) - 20))
    d = doc(p)
    a = analyse(d)
    got = by_cell(a)
    assert got and all("Row note" not in s.text for s in got.values())
    assert all("Enjoy the backing" not in s.text for s in got.values())
    prose = [
        c.text
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "prose"
    ]
    assert any("Enjoy the backing" in t for t in prose)  # kept as text of its own, not lost


def test_rules_that_run_through_the_notes_column_make_it_a_notes_column() -> None:
    """The control: the same panel text IS a note when the row rules extend under it."""
    from tests.unit.pdf_builders import COL_DX, COL_X0

    key = [key_line("Key: Y=Yes N=No")]
    base = text_page(
        1,
        ROWS,
        COLS,
        full("Y"),
        key=key,
        notes={1: "Not eligible in some places"},
        notes_header="Guidelines",
    )
    got = by_cell(run(ruled(base, COL_X0 + COL_DX * len(COLS) + 160)))
    assert "Not eligible in some places" in got[(1, 0)].text


# ---- one cell, two marks ("*/✓"): both are reported, neither is picked ---------------------------


def test_a_cell_with_two_key_symbols_reports_both_meanings_and_is_not_quarantined() -> None:
    key = [key_line("Key: Y=Yes N=No")]
    cells = full("Y") | {(1, 2): "Y/N"}
    a = run(text_page(1, ROWS, COLS, cells, key=key))
    both = by_cell(a)[(1, 2)]
    assert both.meaning == "Both marks are shown: Yes; No"
    assert both.text.endswith("Column C: Both marks are shown: Yes; No.")
    assert (
        not a.matrices[0].is_quarantined and len(by_cell(a)) == 12
    )  # every cell has its statement


def test_a_slash_word_with_a_part_that_is_not_a_key_symbol_is_not_a_mark() -> None:
    key = [key_line("Key: Y=Yes N=No")]
    a = run(text_page(1, ROWS, COLS, full("Y") | {(1, 2): "Y/Q"}, key=key))
    assert (1, 2) not in by_cell(a)  # unchanged behaviour: nothing is guessed


def test_a_symbol_that_contains_a_slash_still_matches_directly() -> None:
    """biBERK's "N/A" is one key symbol: it must not be split into "N" and "A"."""
    key = [key_line("Key: Y=Yes N=No N/A=Not Applicable")]
    got = by_cell(run(text_page(1, ROWS, COLS, full("Y") | {(1, 2): "N/A"}, key=key)))
    assert got[(1, 2)].meaning == "Not Applicable"


# ---- the notes zone ends where the rules end; a header caveat is not also a row note -------------


def test_a_notes_zone_under_rules_stops_at_the_rules_not_the_page_edge() -> None:
    """Rules 45pt past the last mark pass MIN_NOTES_ROOM, and a headline sits above-right (as on Chubb):
    the panel right of the rules must still not become anyone's row note."""
    from tests.unit.pdf_builders import COL_DX, COL_X0

    key = [key_line("Key: Y=Yes N=No")]
    p = panel(ruled(text_page(1, ROWS, COLS, full("Y"), key=key), COL_X0 + COL_DX * len(COLS) + 30))
    got = by_cell(run(p))
    assert got and all("Row note" not in s.text for s in got.values())


def test_an_unruled_table_with_a_notes_title_still_reads_its_notes_column() -> None:
    key = [key_line("Key: Y=Yes N=No")]
    p = text_page(
        1,
        ROWS,
        COLS,
        full("Y"),
        key=key,
        notes={2: "note-a"},
        notes_header="Guidelines",
    )
    assert p.lines == ()
    got = by_cell(run(p))
    assert "Row note" in got[(2, 0)].text and "note-a" in got[(2, 0)].text


def test_a_word_in_the_header_caveat_is_never_also_the_first_rows_note() -> None:
    from dataclasses import replace

    from tests.unit.pdf_builders import COL_DX, COL_X0, ROW_Y0, word

    key = [key_line("Key: Y=Yes N=No")]
    base = text_page(1, ROWS, COLS, full("Y"), key=key, notes_header="NOTES")
    x = COL_X0 + COL_DX * len(COLS) + 20
    caveat = (
        word("caveat-first-line", x, ROW_Y0 - 52, 120.0),  # starts in the header block, two lines
        word("caveat-tail", x, ROW_Y0 - 34, 120.0),  # its centre sits at the header's bottom edge
    )
    p = ruled(replace(base, words=(*base.words, *caveat)), COL_X0 + COL_DX * len(COLS) + 160)
    from core.chunking.chunk import ChunkConfig, chunk_document

    d = doc(p)
    a = analyse(d)
    got = by_cell(a)
    assert got and all("Row note" not in s.text for s in got.values())
    texts = [c.text for c in chunk_document(d, a, ChunkConfig("carrier_published"))]
    assert any("caveat-tail" in t for t in texts)  # still said, as a table note
