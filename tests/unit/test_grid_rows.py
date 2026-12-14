"""Grid cells become row drafts and confirm-queue entries (ADR 0055, P4b B4).

Synthetic geometry, fictitious labels ("Row one"), headers ("Column A"), wordings ("Meaning one") and
codes ("code-a"). Every level and code below is a TEST value standing for a human confirmation made in
the test; nothing here is a claim about any carrier's document.
"""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from PIL import Image, ImageDraw

from core.chunking.grid import EMPTY, LABEL_NOT_PLACED, OK, TWO_MARKS
from core.chunking.page_key import document_keys
from core.chunking.render import PageImage
from core.enrichment.confirmed_levels import CONFIRMED_ENTRY, level_table
from core.enrichment.grid_rows import (
    GRID_SECTION_LINE_IGNORED,
    KEY_INCOMPLETE,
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
from core.models.blocks import Page, Shape, Word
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
    """An empty cell makes no row and no unknown. (An "NA" cell is empty only when the key prints no
    "N/A: <wording>" line for it: ADR 0055 addendum A1, test_an_na_cell_is_the_wording_the_key_prints_for_it.)"""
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


def _drawn_grid(cell_inks: tuple[float, float]) -> tuple[Page, PageImage]:
    """A drawn key row (one colour, inks 1.0 / 0.45 / 0.2 for "Meaning one" / "two" / "three") and a
    one-row grid whose two drawn cells have the given inks, each drawn filling `ink` of its width."""
    blue = "0058a4"
    key = [(square(25 + 120 * i, 305, blue, 20.0), ink) for i, ink in enumerate([1.0, 0.45, 0.2])]
    cells = [(square(200 + 40 * i, 105, blue, 20.0), ink) for i, ink in enumerate(cell_inks)]
    words: list[Word] = [
        word("Meaning one", 40, 300, 70.0), word("Meaning two", 160, 300, 70.0),
        word("Meaning three", 280, 300, 70.0),
        word("Column A", 185, 70, 30.0), word("Column B", 225, 70, 30.0),
        word("Row one", 40, 100, 50.0),
    ]  # fmt: skip
    im = Image.new("RGB", (400, 600), "white")
    draw = ImageDraw.Draw(im)
    shapes: list[Shape] = []
    for s, ink in key + cells:
        b = s.box
        draw.rectangle((b.x0, b.y0, b.x0 + round(b.w * ink) - 1, b.y1 - 1), fill="#" + str(s.fill))
        shapes.append(s)
    return Page(PAGE, 400.0, 600.0, tuple(words), tuple(shapes)), PageImage(im, 400.0)


def test_a_missed_drawn_wording_makes_the_drawn_cells_unknown() -> None:
    """Guard (ADR 0055 B8). Without it, a cell inked for the missed "Meaning three" (0.3) matches its
    same-colour neighbour "Meaning two" (0.45) inside the 0.17 band: a WRONG wording. The key row
    holds a labelled swatch no keyed wording explains, so every drawn hit is unknown instead."""
    page, img = _drawn_grid((1.0, 0.3))
    cfg = CellConfig(0.17, 0.02, None)
    names = ["Meaning one", "Meaning two", "Meaning three"]
    full = read_cells(page, img, ["Row one"], document_keys([(page, img)], names), cfg)
    assert [(c.wording, c.reason) for c in full] == [("Meaning one", OK), ("Meaning three", OK)]
    keys = document_keys([(page, img)], names[:2])
    assert keys.drawn_incomplete is True
    unguarded = read_cells(page, img, ["Row one"], replace(keys, drawn_incomplete=False), cfg)
    assert [c.wording for c in unguarded] == ["Meaning one", "Meaning two"]  # the risk: WRONG
    got = read_cells(page, img, ["Row one"], keys, cfg)
    assert [(c.wording, c.reason) for c in got] == [(None, KEY_INCOMPLETE)] * 2
    n = rows_from_cells(got, TABLE, {(PAGE, "Column A"): ("code-a",)}, PAGE, ctx()).counts
    assert n[f"unknown:{KEY_INCOMPLETE}"] == 2 and n["cells_with_wording"] == 0


def _token_grid(cell_colours: tuple[str, str, str]) -> Page:
    red, green = "d13239", "41ad49"
    words: list[Word] = [
        word("•", 20, 300, 5.0, colour=red), word("Meaning one", 30, 300, 70.0),
        word("•", 120, 300, 5.0, colour=green), word("Meaning two", 130, 300, 70.0),
        word("Column A", 185, 80, 30.0), word("Column B", 225, 80, 30.0),
        word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0),
        word("•", 198, 100, 5.0, colour=cell_colours[0]),
        word("•", 238, 100, 5.0, colour=cell_colours[1]),
        word("•", 198, 120, 5.0, colour=cell_colours[2]),
    ]  # fmt: skip
    return Page(PAGE, 400.0, 600.0, tuple(words), ())


def test_more_token_signatures_in_the_cells_than_token_keys_makes_the_page_unknown() -> None:
    """Guard (ADR 0055 B8), per page: the cells' token marks show three (glyph, colour) signatures,
    their own colours before any snap, and the key has two. A shade near red ("c22026") would snap to
    red and read "Meaning one": a missed wording could be read as its neighbour. Every token hit on
    the page becomes unknown. Two signatures for two keys: unchanged."""
    red, green = "d13239", "41ad49"
    cfg = CellConfig(0.17, 0.02, None)
    names = ["Meaning one", "Meaning two"]
    ok = read_cells(_token_grid((red, green, green)), None, ["Row one", "Row two"], names, cfg)
    assert [c.reason for c in ok] == [OK, OK, OK, EMPTY]
    got = read_cells(_token_grid((red, green, "c22026")), None, ["Row one", "Row two"], names, cfg)
    assert [(c.wording, c.reason) for c in got] == [(None, KEY_INCOMPLETE)] * 3 + [(None, EMPTY)]


def _na_grid(key_prints_na: bool) -> list[Word]:
    """A key of a red bullet ("Meaning one") and, when printed, "N/A: Meaning two"; a grid whose
    Column B holds the text "NA" in Row one and "XY" in Row two."""
    red = "d13239"
    key = [word("N/A: Meaning two", 120, 300, 110.0, colour="000000")] if key_prints_na else []
    return [
        word("•", 20, 300, 5.0, colour=red), word("Meaning one", 30, 300, 70.0), *key,
        word("Column A", 185, 80, 30.0), word("Column B", 225, 80, 30.0),
        word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0),
        word("•", 198, 100, 5.0, colour=red), word("NA", 236, 100, 10.0, colour="000000"),
        word("•", 198, 120, 5.0, colour=red), word("XY", 236, 120, 10.0, colour="000000"),
    ]  # fmt: skip


def test_an_na_cell_is_the_wording_the_key_prints_for_it() -> None:
    """Owner ruling 2026-12-14 (ADR 0055 addendum A1): a cell holding only "NA" (or "N/A") is a mark
    of the key's "N/A: <wording>" line, so it makes a row like any marked cell. Other text is not."""
    page = Page(PAGE, 400.0, 600.0, tuple(_na_grid(True)), ())
    got = read_cells(page, None, ["Row one", "Row two"], ["Meaning one", "Meaning two"],
                     CellConfig(0.17, 0.02, None))  # fmt: skip
    by_cell = {(c.label, c.header): (c.wording, c.reason) for c in got}
    assert by_cell == {
        ("Row one", "Column A"): ("Meaning one", OK),
        ("Row one", "Column B"): ("Meaning two", OK),
        ("Row two", "Column A"): ("Meaning one", OK),
        ("Row two", "Column B"): (None, EMPTY),
    }


def test_an_na_cell_is_empty_when_the_key_prints_no_abbreviation_for_it() -> None:
    page = Page(PAGE, 400.0, 600.0, tuple(_na_grid(False)), ())
    got = read_cells(page, None, ["Row one", "Row two"], ["Meaning one", "Meaning two"],
                     CellConfig(0.17, 0.02, None))  # fmt: skip
    assert {c.header for c in got} == {"Column A"}  # "NA" text is no mark: Column B never forms
    assert all(c.wording == "Meaning one" for c in got)
