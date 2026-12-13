"""Grid cells become row drafts and confirm-queue entries (ADR 0055, P4b B4).

Synthetic geometry, fictitious labels ("Row one"), headers ("Column A"), wordings ("Meaning one") and
codes ("code-a"). Every level and code below is a TEST value standing for a human confirmation made in
the test; nothing here is a claim about any carrier's document.
"""

from datetime import UTC, datetime
from uuid import UUID

from core.chunking.grid import EMPTY, LABEL_NOT_PLACED, OK, TWO_MARKS
from core.chunking.page_key import document_keys
from core.enrichment.confirmed_levels import CONFIRMED_ENTRY, level_table
from core.enrichment.grid_rows import (
    GRID_SECTION_LINE_IGNORED,
    LEVEL_SOURCE,
    ROWS_NO_CODE,
    STATUS_AND_CELL_DISAGREE,
    CellConfig,
    CellMeaning,
    GridContext,
    read_cells,
    rows_from_cells,
    section_rows_off_grid,
)
from core.enrichment.level_words import UNMAPPED
from core.enrichment.reader_ingest import EXTRACTOR, attach_section_rows
from core.enrichment.sections_rows import SectionRow
from core.models.appetite import AppetiteDraft
from core.models.blocks import Page, Word
from core.models.ingest import IncomingChunk
from core.models.legend import StoredLegendEntry
from tests.unit.pdf_builders import square, word

NOW = datetime(2026, 12, 13, tzinfo=UTC)
PAGE = 1
EVIDENCE = (("cell_signature", "|0058a4|0.700"), ("cell_ink_distance", "0.010"))


def entry(n: int, wording: str, level: str) -> StoredLegendEntry:
    """A TEST confirmation by a named human of one legend wording's level."""
    return StoredLegendEntry(UUID(int=n), UUID(int=99), PAGE, "legend", None, False, wording,
                             wording, level, "anurag", NOW)  # fmt: skip


TABLE = level_table([entry(1, "Meaning one", "target"), entry(2, "Meaning two", "declined")], 0.9)


def cell(label: str, header: str | None, wording: str | None, reason: str = OK) -> CellMeaning:
    return CellMeaning(label, header, wording, reason, False, EVIDENCE if wording else ())


def ctx(statuses: dict[str, str | None] | None = None) -> GridContext:
    return GridContext(statuses or {}, "r-test")


def test_cell_level_only_from_confirmed_entry() -> None:
    cells = [
        cell("Row one", "Column A", "Meaning one"),
        cell("Row two", "Column A", "Meaning three"),
    ]
    got = rows_from_cells(cells, TABLE, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx())
    one, three = got.rows
    assert (one.appetite, one.raw_label, one.lob_code) == ("target", "Meaning one", "code-a")
    prov = dict(one.reader)
    assert prov["level_source"] == LEVEL_SOURCE == "cell"
    assert prov["level_evidence"] == f"{CONFIRMED_ENTRY}:{UUID(int=1)}"
    assert prov["cell_signature"] == "|0058a4|0.700" and prov["review_reason"] is None
    assert three.appetite == "unknown"  # "Meaning three" has no confirmed entry: never guessed
    assert dict(three.reader)["review_reason"] == UNMAPPED
    assert "level_evidence" not in dict(three.reader)
    empty = rows_from_cells(cells, {}, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx())
    assert {r.appetite for r in empty.rows} == {"unknown"}  # no table: no level


def test_status_and_cell_disagree_is_unknown() -> None:
    cells = [cell("Row one", "Column A", "Meaning one"), cell("Row two", "Column A", "Meaning one")]
    statuses: dict[str, str | None] = {"Row one": "Meaning two", "Row two": "meaning one"}
    got = rows_from_cells(cells, TABLE, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx(statuses))
    by_label = {r.class_label: r for r in got.rows}
    assert by_label["Row one"].appetite == "unknown"
    assert dict(by_label["Row one"].reader)["review_reason"] == STATUS_AND_CELL_DISAGREE
    assert by_label["Row two"].appetite == "target"  # the status says what the cell says
    assert got.counts[STATUS_AND_CELL_DISAGREE] == 1


def test_empty_or_na_cell_makes_no_row() -> None:
    """An "NA" printed with no mark is an empty cell to the grid: no mark, no row, no unknown."""
    cells = [cell("Row one", "Column A", None, EMPTY), cell("Row two", "Column A", None, EMPTY)]
    got = rows_from_cells(cells, TABLE, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx())
    assert got.rows == ()
    assert got.counts["cells_empty"] == 2
    assert not any(k.startswith("unknown:") for k in got.counts)


def test_grid_class_ignores_section_line() -> None:
    def row(label: str) -> SectionRow:
        d = AppetiteDraft("Column A Column B", label, "unknown", "", 0.9, label, PAGE)
        return SectionRow(d, UNMAPPED, None, None, "Column A Column B", "section")

    rows = (row("Row one"), row("Row off grid"))
    cells = [
        cell("Row one", "Column A", "Meaning one"),
        cell("Row lost", None, None, LABEL_NOT_PLACED),
    ]
    kept, ignored = section_rows_off_grid(rows, cells)
    assert [r.draft.class_label for r in kept] == ["Row off grid"]
    assert ignored == 1  # B6 reports it as the signal named below
    assert GRID_SECTION_LINE_IGNORED == "grid_section_line_ignored"
    got = rows_from_cells(cells, TABLE, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx())
    assert (
        dict(got.rows[0].reader)["lob_text"] == "Column A"
    )  # the column header, not the section's


def test_header_without_confirmed_code_counts_and_makes_no_row() -> None:
    cells = [cell("Row one", "Column A", "Meaning one"), cell("Row one", "Column B", "Meaning two")]
    codes = {(PAGE, "Column B"): ("code-b",), (PAGE + 1, "Column A"): ("code-a",)}
    got = rows_from_cells(cells, TABLE, codes, PAGE, ctx())
    assert [(r.lob_code, r.appetite) for r in got.rows] == [("code-b", "declined")]
    assert got.counts[ROWS_NO_CODE] == 1 and got.counts["rows_written"] == 1


def test_one_row_per_confirmed_code_of_a_header() -> None:
    cells = [cell("Row one", "Column A", "Meaning one")]
    got = rows_from_cells(cells, TABLE, {(PAGE, "Column A"): ("code-a", "code-b")}, PAGE, ctx())
    assert [r.lob_code for r in got.rows] == ["code-a", "code-b"]
    assert {r.appetite for r in got.rows} == {"target"}


def test_header_wordings_become_lob_candidates() -> None:
    cells = [
        cell("Row one", "Column A", "Meaning one"),
        cell("Row two", "Column A", None, EMPTY),
        cell("Row one", "Column B", None, TWO_MARKS),
        cell("Row lost", None, None, LABEL_NOT_PLACED),
    ]
    got = rows_from_cells(cells, TABLE, {}, PAGE, ctx())
    assert [(c.page, c.kind, c.wording, c.evidence, c.mark) for c in got.lobs] == [
        (PAGE, "lob", "Column A", "Column A", None),
        (PAGE, "lob", "Column B", "Column B", None),
    ]


def test_unknown_reasons_are_counted_not_rowed() -> None:
    cells = [
        cell("Row one", "Column A", None, TWO_MARKS),
        cell("Row two", "Column A", None, "outside_band"),
        cell("Row three", None, None, "no_header"),
        cell("Row four", None, None, LABEL_NOT_PLACED),
        cell("Row five", "Column A", None, "unmeasurable_mark"),
        cell("Row six", "Column A", None, "ink_outside_band"),
        CellMeaning("Row seven", "Column A", "Meaning one", OK, True, EVIDENCE),
    ]
    got = rows_from_cells(cells, TABLE, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx())
    assert [r.class_label for r in got.rows] == ["Row seven"]
    assert dict(got.rows[0].reader)["cell_near_miss"] == "true"
    for reason in (TWO_MARKS, "outside_band", "no_header", LABEL_NOT_PLACED,
                   "unmeasurable_mark", "ink_outside_band"):  # fmt: skip
        assert got.counts[f"unknown:{reason}"] == 1, reason
    assert got.counts["near_miss"] == 1 and got.counts["cells"] == 7


def test_non_grid_reader_row_provenance_unchanged() -> None:
    """A section row's provenance is exactly the five keys (+ level_evidence when set) it had before
    B4; the grid keys come only on grid rows."""
    d = AppetiteDraft("Line one", "Row one", "target", "Heading one", 0.9, "Row one", PAGE)
    row = SectionRow(d, None, "Heading one", "heading", "Line one", "section", "confirmed_entry:x")
    chunk = IncomingChunk("h", "s", "s|1", "S", 1, "Row one", 2, "list", "carrier_published",
                          page_start=PAGE)  # fmt: skip
    (out,), _ = attach_section_rows([(chunk, (row,))], "r-test", {(PAGE, "Line one"): ("code-1",)})
    assert out.appetite[0].reader == (
        ("extractor", EXTRACTOR), ("reader_version", "r-test"), ("level_source", "heading"),
        ("review_reason", None), ("lob_text", "Line one"), ("level_evidence", "confirmed_entry:x"),
    )  # fmt: skip
    grid = rows_from_cells([cell("Row one", "Column A", "Meaning one")], TABLE,
                           {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx()).rows[0]  # fmt: skip
    assert [k for k, _ in grid.reader][:2] == ["extractor", "reader_version"]
    assert dict(grid.reader)["grid"] == "true" and dict(grid.reader)["extractor"] == EXTRACTOR


def test_read_cells_reads_coloured_text_token_marks() -> None:
    """A bullet printed as a coloured WORD is no glyph mark; read_cells builds marks for words that
    are a token of the page's own key, and match_cell names them by glyph and colour."""
    red, green = "d13239", "41ad49"
    words: list[Word] = [
        word("•", 20, 300, 5.0, colour=red), word("Meaning one", 30, 300, 70.0),
        word("•", 120, 300, 5.0, colour=green), word("Meaning two", 130, 300, 70.0),
        word("Column A", 185, 80, 30.0), word("Column B", 225, 80, 30.0),
        word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0),
        word("•", 198, 100, 5.0, colour=red), word("•", 238, 100, 5.0, colour=green),
        word("•", 198, 120, 5.0, colour=green),
    ]  # fmt: skip
    page = Page(PAGE, 400.0, 600.0, tuple(words), ())
    got = read_cells(page, None, ["Row one", "Row two"], ["Meaning one", "Meaning two"],
                     CellConfig(0.17, 0.02, None))  # fmt: skip
    by_cell = {(c.label, c.header): (c.wording, c.reason) for c in got}
    assert by_cell == {
        ("Row one", "Column A"): ("Meaning one", OK),
        ("Row one", "Column B"): ("Meaning two", OK),
        ("Row two", "Column A"): ("Meaning two", OK),
        ("Row two", "Column B"): (None, EMPTY),
    }
    sig = dict(next(c for c in got if c.wording == "Meaning one").evidence)["cell_signature"]
    assert sig == f"•|{red}|"


def test_a_drawn_fill_around_a_token_mark_is_its_cell_not_a_second_mark() -> None:
    """ADR 0055 B6 (measured on a real grid: a white token printed on a coloured cell fill gave
    two_marks). A drawn shape that wholly holds a glyph or token mark is that mark's fill; the mark is
    the cell's. A drawn mark with no glyph inside stays a mark."""
    red, green, fill = "d13239", "41ad49", "c22026"
    words: list[Word] = [
        word("•", 20, 300, 5.0, colour=red), word("Meaning one", 30, 300, 70.0),
        word("•", 120, 300, 5.0, colour=green), word("Meaning two", 130, 300, 70.0),
        word("Column A", 185, 80, 30.0), word("Column B", 225, 80, 30.0),
        word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0),
        word("•", 198, 100, 5.0, colour=red), word("•", 238, 100, 5.0, colour=green),
        word("•", 198, 120, 5.0, colour=green),
    ]  # fmt: skip
    shapes = (square(200.5, 105.0, fill, 14.0),)  # the fill under Row one / Column A's token
    page = Page(PAGE, 400.0, 600.0, tuple(words), shapes)
    got = read_cells(page, None, ["Row one", "Row two"], ["Meaning one", "Meaning two"],
                     CellConfig(0.17, 0.02, None))  # fmt: skip
    by_cell = {(c.label, c.header): (c.wording, c.reason) for c in got}
    assert by_cell[("Row one", "Column A")] == ("Meaning one", OK)
    lone = Page(PAGE, 400.0, 600.0, tuple(words), (square(240.5, 125.0, fill, 14.0),))
    got = read_cells(lone, None, ["Row one", "Row two"], ["Meaning one", "Meaning two"],
                     CellConfig(0.17, 0.02, None))  # fmt: skip
    by_cell = {(c.label, c.header): (c.wording, c.reason) for c in got}
    assert by_cell[("Row two", "Column B")][0] is None  # a drawn mark alone: no key of its kind


def test_read_cells_uses_the_document_key_on_a_page_that_prints_none() -> None:
    """Rule C (ADR 0055 B7): a grid page that prints no key reads its cells against the document's
    key, measured where it is printed; given only wordings, the same page has no key (as before)."""
    red, green = "d13239", "41ad49"
    key_words: list[Word] = [
        word("•", 20, 300, 5.0, colour=red), word("Meaning one", 30, 300, 70.0),
        word("•", 120, 300, 5.0, colour=green), word("Meaning two", 130, 300, 70.0),
    ]  # fmt: skip
    grid_words: list[Word] = [
        word("Column A", 185, 80, 30.0), word("Column B", 225, 80, 30.0),
        word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0),
        word("•", 198, 100, 5.0, colour=red), word("•", 238, 100, 5.0, colour=green),
        word("•", 198, 120, 5.0, colour=green),
    ]  # fmt: skip
    names = ["Meaning one", "Meaning two"]
    keys = document_keys([(Page(1, 400.0, 600.0, tuple(key_words), ()), None)], names)
    page = Page(2, 400.0, 600.0, tuple(grid_words), ())
    cfg = CellConfig(0.17, 0.02, None)
    got = read_cells(page, None, ["Row one", "Row two"], keys, cfg)
    assert {(c.label, c.header): (c.wording, c.reason) for c in got} == {
        ("Row one", "Column A"): ("Meaning one", OK),
        ("Row one", "Column B"): ("Meaning two", OK),
        ("Row two", "Column A"): ("Meaning two", OK),
        ("Row two", "Column B"): (None, EMPTY),
    }
    alone = read_cells(page, None, ["Row one", "Row two"], names, cfg)
    assert {c.wording for c in alone} == {None}  # the page's own key: none printed
