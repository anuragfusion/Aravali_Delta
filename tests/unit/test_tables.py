"""Symbol-coded matrices: geometry in, statements and findings out. Abstract tables only."""

from dataclasses import replace

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import analyse
from tests.unit.pdf_builders import (
    BLUE,
    COLS,
    GREEN,
    LEGEND,
    RED,
    ROWS,
    Spec,
    doc,
    full_marks,
    page,
    square,
    word,
)

pytestmark = pytest.mark.unit


def run(*specs: Spec):  # type: ignore[no-untyped-def]
    return analyse(doc(*[page(i + 1, s) for i, s in enumerate(specs)]))


def base(**over: object) -> Spec:
    kw: dict[str, object] = {"rows": ROWS, "cols": COLS, "marks": full_marks()}
    return Spec(**(kw | over))  # type: ignore[arg-type]


def codes(a, severity: str = "error") -> list[str]:  # type: ignore[no-untyped-def]
    return a.report.codes(severity)


def test_every_populated_cell_becomes_one_statement_carrying_both_axis_labels() -> None:
    marks = {(0, 0): GREEN, (1, 0): GREEN, (1, 2): RED, (2, 2): RED, (3, 1): BLUE}
    _, stmts = run(base(marks=marks)).statements[0]
    got = {(s.row_label, s.column_label, s.meaning) for s in stmts}
    assert got == {
        ("Row 1", "Column A", "Meaning one"),
        ("Row 2", "Column A", "Meaning one"),
        ("Row 2", "Column C", "Meaning two"),
        ("Row 3", "Column C", "Meaning two"),
        ("Row 4", "Column B", "Meaning three"),
    }
    assert all(
        s.row_label in s.text and s.column_label in s.text and s.meaning in s.text for s in stmts
    )


def test_a_blank_cell_produces_no_statement_it_is_not_a_decline() -> None:
    marks = full_marks()
    del marks[(2, 1)]
    _, stmts = run(base(marks=marks)).statements[0]
    assert len(stmts) == len(ROWS) * len(COLS) - 1
    assert not any(s.row_label == "Row 3" and s.column_label == "Column B" for s in stmts)


def test_a_colours_meaning_comes_only_from_the_legend() -> None:
    swapped = {GREEN: "Declined", RED: "Written", BLUE: "Maybe"}
    _, stmts = run(base(legend=swapped)).statements[0]
    assert {s.meaning for s in stmts} == {"Declined"}  # green is whatever THIS legend says


def test_a_legend_on_another_page_is_found_and_attached() -> None:
    a = run(base(), base(legend=None))
    second, stmts = a.statements[1]
    assert not second.is_quarantined and second.legend_page == 1 and len(stmts) == 12
    assert "legend_from_other_page" in a.report.codes("info")


def test_a_coded_matrix_with_no_legend_is_quarantined_and_indexes_nothing() -> None:
    a = run(base(legend=None))
    m, stmts = a.statements[0]
    assert m.is_quarantined and "no_legend" in codes(a) and stmts == ()
    chunks = chunk_document(doc(page(1, base(legend=None))), a, ChunkConfig("carrier_published"))
    assert not any(c.chunk_kind == "table_row" for c in chunks)  # nothing from the table is indexed
    held = [c for c in chunks if c.chunk_kind == "table_block"]
    assert (
        len(held) == 1
        and held[0].is_quarantined
        and "no_legend" in (held[0].quarantine_reason or "")
    )


def test_a_colour_missing_from_the_legend_quarantines_the_table() -> None:
    a = run(base(legend={GREEN: "Meaning one"}, marks={**full_marks(), (0, 0): RED}))
    assert "colour_without_meaning" in codes(a) and a.statements[0][1] == ()


def test_a_table_spanning_three_pages_carries_its_header_forward() -> None:
    a = run(base(), base(headers=False), base(headers=False))
    assert [m.columns for m in a.matrices] == [tuple(COLS)] * 3
    assert a.report.statements == 36 and not codes(a)
    assert sum(f.code == "header_carried" for f in a.report.findings) == 2


def untitled(number: int, spec: Spec):  # type: ignore[no-untyped-def]
    """The page with nothing above the table but its column headers."""
    p = page(number, spec)
    return replace(p, words=tuple(w for w in p.words if w.text != spec.caption))


def test_a_column_header_is_never_the_tables_caption() -> None:
    a = analyse(doc(untitled(1, base())))
    assert a.matrices[0].caption == "" and a.matrices[0].columns == tuple(COLS)


def test_a_continuation_page_with_no_title_of_its_own_keeps_the_tables_title() -> None:
    """ADR 0061: a guide that repeats only its header row on each page."""
    a = analyse(doc(page(1, base()), untitled(2, base()), untitled(3, base())))
    assert [m.caption for m in a.matrices] == ["Sample Table"] * 3
    assert sum(f.code == "caption_carried" for f in a.report.findings) == 2


def test_a_title_is_not_carried_to_a_page_whose_columns_do_not_line_up() -> None:
    narrow = base(cols=COLS[:2], marks={(r, c): GREEN for r in range(4) for c in range(2)})
    a = analyse(doc(page(1, base()), untitled(2, narrow)))
    assert [m.caption for m in a.matrices] == ["Sample Table", ""]


def test_a_page_without_a_header_that_does_not_line_up_is_not_given_one() -> None:
    narrow = base(
        headers=False, cols=COLS[:2], marks={(r, c): GREEN for r in range(4) for c in range(2)}
    )
    a = run(base(), narrow)
    assert "column_without_header" in codes(a)


def test_rotated_headers_are_read_and_matched_to_their_columns() -> None:
    a = run(base(rotated=True))
    assert a.matrices[0].columns == tuple(COLS) and not codes(a)


def test_a_glyph_on_a_mark_adds_the_meaning_the_legend_gives_it() -> None:
    a = run(base(glyph_cells={(0, 1)}))
    _, stmts = a.statements[0]
    target = next(s for s in stmts if (s.row, s.col) == (0, 1))
    assert "Extra meaning" in target.text
    assert "Extra meaning" not in next(s for s in stmts if (s.row, s.col) == (0, 0)).text


def test_a_second_mark_in_an_occupied_cell_is_an_error_not_silently_dropped() -> None:
    twin = square(300.0 + 1, 150.0 + 1, RED, size=10.0)  # sits on top of cell (0, 0)
    a = run(base(extra_shapes=[twin]))
    assert "mark_in_occupied_cell" in codes(a) and a.statements[0][1] == ()


def test_text_that_was_not_given_a_role_is_reported_with_the_text() -> None:
    stray = word("MYSTERY ANNOTATION", 312.0, 170.0, 90.0)
    a = run(base(extra_words=[stray]))
    msgs = [f.message for f in a.report.findings if f.code == "unaccounted_text"]
    assert msgs and "MYSTERY ANNOTATION" in msgs[0]


def test_decorative_marks_outside_the_table_are_ignored_but_counted() -> None:
    a = run(base(extra_shapes=[square(20.0, 20.0, BLUE), square(60.0, 20.0, BLUE)]))
    assert "decorative_marks" in a.report.codes("info") and not codes(a)


def test_a_row_with_no_label_quarantines_the_table() -> None:
    a = run(base(rows=["Row 1", "", "Row 3", "Row 4"]))
    assert "row_without_label" in codes(a)


def test_a_column_with_marks_but_no_header_quarantines_the_table() -> None:
    a = run(base(cols=["Column A", "", "Column C"]))
    assert "column_without_header" in codes(a)


def test_two_columns_with_the_same_header_are_ambiguous() -> None:
    a = run(base(cols=["Column A", "Column A", "Column C"]))
    assert "duplicate_column_header" in codes(a)


def test_a_page_with_no_text_is_flagged_as_needing_ocr() -> None:
    blank = page(1, Spec(rows=[], cols=[], marks={}, legend=None, caption=""))
    a = analyse(doc(blank))
    assert "page_without_text" in a.report.codes("warn")


def test_a_trusted_table_reports_full_coverage_and_no_errors() -> None:
    a = run(base())
    assert a.report.quarantined == 0 and not codes(a) and a.report.coverage == pytest.approx(1.0)


def test_the_meaning_label_text_is_copied_from_the_legend_unchanged() -> None:
    _, stmts = run(base()).statements[0]
    assert {s.meaning for s in stmts} == {LEGEND[GREEN]}


def test_a_legend_glyph_that_no_cell_carries_is_reported_not_ignored() -> None:
    """The guide may draw the symbol as an image, which this parser cannot read: say so."""
    a = run(base(legend_glyph=True))
    assert "legend_glyph_unused" in a.report.codes("warn") and not codes(
        a
    )  # no render to read it from


def test_a_legend_glyph_that_a_cell_carries_is_not_reported() -> None:
    assert "legend_glyph_unused" not in run(base(glyph_cells={(0, 0)})).report.codes("warn")


def test_a_few_stray_marks_that_do_not_form_a_table_are_reported_not_dropped_silently() -> None:
    sparse = Spec(rows=["Row 1"], cols=["Column A"], marks={(0, 0): GREEN, (0, 1): GREEN})
    a = run(sparse)
    assert not a.matrices and "marks_without_table" in a.report.codes("info")


def _pattern(colours: tuple[str, ...]):  # type: ignore[no-untyped-def]
    """Squares in a grid with no word beside or above them: a design motif, not a table."""
    from core.models.blocks import Page

    shapes = tuple(
        square(80 + 12 * c, 70 + 12 * r, colours[(r + c) % len(colours)])
        for r in range(5)
        for c in range(6)
        if (r + c) % 3
    )
    return analyse(doc(Page(1, 612.0, 792.0, (word("Some prose here", 300, 400),), shapes)))


def test_one_colour_squares_with_no_label_no_header_and_no_legend_are_decoration_not_a_matrix() -> (
    None
):
    """Nine of ten unlabelled 'matrices' in the corpus (2026-12-10) were one-colour dot motifs beside a
    flyer's headline. They were quarantined as unreadable tables; they are not tables at all."""
    a = _pattern((GREEN,))
    assert not a.matrices and "decoration_not_table" in codes(a, "info")


def test_an_unlabelled_grid_of_two_colours_is_still_a_matrix_and_still_quarantined() -> None:
    """Two colours may carry meaning (pc-manufacturing p5, 24 x 10): a reader that missed its labels
    must stay visible as an unreadable table, never vanish as decoration."""
    a = _pattern((GREEN, RED))
    assert len(a.matrices) == 1 and a.matrices[0].is_quarantined
