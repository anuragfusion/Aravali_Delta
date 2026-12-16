"""The tables reader's document step (ADR 0058, T3). Pure: no IO, no model.

Synthetic geometry, fictitious labels ("Row one"), headers ("Column A"), wordings ("Meaning one") and
codes ("code-a"). The point check (T2) is replaced by fakes everywhere but the one end-to-end test,
which is skipped until T2's `check_page` stops raising NotImplementedError. Nothing here is a claim
about any carrier's document.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest

from core.chunking import page_key
from core.chunking.grid import LABEL_FOUND_TWICE, LABEL_NOT_PLACED, OK
from core.chunking.page_key import PageKeys
from core.chunking.render import PageImage
from core.chunking.tables_schema import TablesReading
from core.enrichment import table_cells as tc
from core.enrichment.grid_rows import CellConfig, CellMeaning, GridSection, apply_grid, queue
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.level_words import UNMAPPED
from core.enrichment.sections_rows import SectionRow
from core.enrichment.table_reader import TableCells, pages_to_render, table_cells, table_counts
from core.models.appetite import AppetiteDraft
from core.models.blocks import Page, ParsedDocument, Word
from tests.unit.pdf_builders import square, word

pytestmark = pytest.mark.unit

CFG = CellConfig(None, 0.0, None)
JOINED = "Column A Column B"  # a grid section's printed line: the joined column headers
KEYS = PageKeys()  # a sentinel: compared by identity below
TEXT = tc.TextKeys({"y": "Meaning one"})


def page(n: int, words: Sequence[Word] = (), shapes: Sequence[Any] = ()) -> Page:
    return Page(n, 612.0, 792.0, tuple(words), tuple(shapes))


def doc(*pages: Page) -> ParsedDocument:
    return ParsedDocument(pages, "test", "0")


def reading(mark: bool = False) -> TablesReading:
    value = {"mark": "a filled square"} if mark else {"text": "Y"}
    rows = [{"label": "Row one", "cells": [{"column": "Column A", **value}]}]
    return TablesReading.model_validate({"tables": [{"columns": ["Column A"], "rows": rows}]})


def sec(n: int, *labels: str) -> GridSection:
    return GridSection(n, tuple((label, None) for label in labels), JOINED, ())


def legend(n: int, wording: str = "Meaning one", kind: str = "legend") -> LegendCandidate:
    return LegendCandidate(n, kind, None, False, wording, wording)


class Spy:
    """Fakes for T2's check_page / text_keys and page_key.document_keys, recording every call."""

    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.checks: list[tuple[Any, ...]] = []
        self.docs: list[tuple[Any, ...]] = []
        self.texts: list[tuple[Any, ...]] = []
        mp.setattr(tc, "check_page", self.check)
        mp.setattr(tc, "text_keys", self.text)
        mp.setattr(page_key, "document_keys", self.document)

    def check(self, *args: Any) -> tuple[CellMeaning, ...]:
        self.checks.append(args)
        p, labels = args[0], args[3]
        return (CellMeaning(labels[0], "Column A", f"wording-{p.number}", OK, False, ()),)

    def text(self, *args: Any) -> tc.TextKeys:
        self.texts.append(args)
        return TEXT

    def document(self, *args: Any) -> PageKeys:
        self.docs.append(args)
        return KEYS

    @property
    def checked(self) -> list[int]:
        return [a[0].number for a in self.checks]


def test_page_without_reading_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy(monkeypatch)
    d = doc(page(1), page(2), page(3))
    got = table_cells(d, {1: reading(), 2: None}, [sec(1, "Row one"), sec(2, "Row one"),
                                                   sec(3, "Row one")], [], {}, CFG)  # fmt: skip
    assert spy.checked == [1] and set(got.cells) == {1}
    assert got.cells[1][0].wording == "wording-1"


def test_page_with_reading_but_no_verified_label_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = Spy(monkeypatch)
    d = doc(page(1), page(2))
    got = table_cells(d, {1: reading(), 2: reading()}, [sec(1, "Row one"), sec(2)], [], {}, CFG)
    assert spy.checked == [1] and set(got.cells) == {1}


def test_no_verified_class_no_work(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy(monkeypatch)
    got = table_cells(doc(page(1)), {1: reading()}, [], [legend(1)], {}, CFG)
    assert got == TableCells() and not (spy.checks or spy.docs or spy.texts)


def test_labels_are_the_pages_verified_classes_once_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = Spy(monkeypatch)
    secs = [sec(1, "Row one", "Row two"), sec(1, "Row two", "Row three"), sec(2, "Row four")]
    table_cells(doc(page(1), page(2)), {1: reading(), 2: reading()}, secs, [], {}, CFG)
    assert [list(a[3]) for a in spy.checks] == [["Row one", "Row two", "Row three"], ["Row four"]]


def test_keys_built_once_for_the_document_from_key_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule C: one key for the document, measured on every page with a verified class and every page
    the legend was verified on (a heading candidate's page is not a key page), each with its image."""
    spy = Spy(monkeypatch)
    d = doc(page(1), page(2), page(3), page(4))
    img = PageImage.__new__(PageImage)
    cands = [legend(3), legend(3, "Meaning two"), legend(1), legend(4, "Heading", "heading")]
    got = table_cells(d, {1: reading(), 2: reading()}, [sec(1, "Row one"), sec(2, "Row one")],
                      cands, {3: img}, CFG)  # fmt: skip
    assert len(spy.docs) == 1
    pages, wordings = spy.docs[0]
    assert [(p.number, i) for p, i in pages] == [(1, None), (2, None), (3, img)]
    assert list(wordings) == ["Meaning one", "Meaning two"]
    assert got.keys is KEYS and all(a[4] is KEYS for a in spy.checks)


def test_text_keys_passed_through(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy(monkeypatch)
    d = doc(page(1), page(2), page(3))
    cands = [legend(3), legend(2, "Heading", "heading")]
    table_cells(d, {1: reading(), 2: reading()}, [sec(1, "Row one"), sec(2, "Row one")],
                cands, {}, CFG)  # fmt: skip
    assert len(spy.texts) == 1
    pages, given = spy.texts[0]
    assert [p.number for p in pages] == [1, 2, 3] and list(given) == [legend(3)]
    assert all(a[5] is TEXT and a[6] is CFG for a in spy.checks)


def test_each_page_checked_with_its_own_image_and_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy(monkeypatch)
    img = PageImage.__new__(PageImage)
    one, two = reading(), reading(mark=True)
    table_cells(doc(page(1), page(2)), {1: one, 2: two}, [sec(1, "Row one"), sec(2, "Row one")],
                [], {2: img}, CFG)  # fmt: skip
    assert [(a[1], a[2]) for a in spy.checks] == [(None, one), (img, two)]


def drawn_key_page(n: int) -> Page:
    """A drawn swatch beside a legend wording: unmeasured without a render."""
    return page(
        n, [word("Meaning", 34, 20, 40.0), word("one", 77, 20, 20.0)], [square(25, 25, "0058a4")]
    )


def test_pages_to_render_mark_pages_and_unmeasured_key_pages() -> None:
    d = doc(page(1), page(2), page(3), drawn_key_page(4), page(5), page(6))
    readings = {1: reading(mark=True), 2: reading(), 3: reading(mark=True), 5: None}
    secs = [sec(1, "Row one"), sec(2, "Row one"), sec(5, "Row one"), sec(6, "Row one")]
    # 2: text cells only; 3: a mark but no verified class; 5: no reading; 6: no reading at all
    assert pages_to_render(d, readings, secs, [legend(4)]) == [1, 4]


def test_pages_to_render_no_key_page_when_no_mark_cell() -> None:
    """A drawn key is measured only for a mark cell: a text-only document renders nothing."""
    d = doc(page(1), drawn_key_page(4))
    assert pages_to_render(d, {1: reading()}, [sec(1, "Row one")], [legend(4)]) == []


def test_pages_to_render_measured_key_page_not_rendered() -> None:
    """A key page whose key needs no render (a text token) is not rendered."""
    token = page(4, [word("•", 20, 20, 5.0, colour="d13239"), word("Meaning one", 30, 20, 70.0)])
    d = doc(page(1), token)
    assert pages_to_render(d, {1: reading(mark=True)}, [sec(1, "Row one")], [legend(4)]) == [1]


def test_table_counts_keys_and_values() -> None:
    cells = {
        1: (CellMeaning("Row one", "Column A", "Meaning one", OK, False, ()),
            CellMeaning("Row two", None, None, "header_not_found", False, ())),
        2: (CellMeaning("Row one", "Column A", None, "text_not_a_key", False, ()),
            CellMeaning("Row two", "Column A", None, "text_not_a_key", False, ())),
    }  # fmt: skip
    assert table_counts(cells) == {
        "table_cells": 4,
        "table_cell_hits": 1,
        "table_unknown": 3,
        "table_unknown_header_not_found": 1,
        "table_unknown_text_not_a_key": 2,
    }
    assert table_counts({}) == {"table_cells": 0, "table_cell_hits": 0, "table_unknown": 0}


# T2's reasons and whether the class is in a grid for apply_grid: a refused HEADER or ROW means the
# table step verified no grid for the class (its section rows stay); a refused CELL under a verified
# row and header means the class IS in a grid (its section rows go, the cell is an unknown).
REASONS = [
    pytest.param("row_not_a_verified_class", False),
    pytest.param("header_not_found", False),
    pytest.param("header_found_twice", False),
    (LABEL_NOT_PLACED, False),
    (LABEL_FOUND_TWICE, False),
    ("text_not_at_cell", True),
    ("text_not_a_key", True),
    ("no_mark_at_cell", True),
    ("two_marks", True),
]


def section_row(label: str) -> SectionRow:
    d = AppetiteDraft(JOINED, label, "unknown", "", 0.9, label, 1)
    return SectionRow(d, UNMAPPED, None, None, JOINED, "section")


@pytest.mark.parametrize(("reason", "is_grid"), REASONS)
def test_apply_grid_with_table_reasons(reason: str, is_grid: bool) -> None:
    s = replace(sec(1, "Row one"), rows=(section_row("Row one"),))
    cells = {1: (CellMeaning("Row one", None, None, reason, False, ()),)}
    out = apply_grid([s], cells, {}, {}, "r-test")
    assert out.counts["grid_section_rows_dropped"] == int(is_grid)
    assert len(out.rows[0]) == int(not is_grid)
    assert out.drafts == ((),) and out.lobs == ()


def test_apply_grid_and_queue_take_table_headers() -> None:
    """A checked hit writes under its confirmed header code; the headers found on the page are queued
    once, a refused header (None) never is, and the grid section's joined line leaves the queue."""
    s = replace(sec(1, "Row one", "Row two"), rows=(section_row("Row one"),))
    cells = {1: (CellMeaning("Row one", "Column A", "Meaning one", OK, False, ()),
                 CellMeaning("Row one", "Column B", None, "text_not_at_cell", False, ()),
                 CellMeaning("Row two", "Column A", None, "text_not_a_key", False, ()),
                 CellMeaning("Row two", None, None, "header_not_found", False, ()))}  # fmt: skip
    out = apply_grid([s], cells, {}, {(1, "Column A"): ("code-a",)}, "r-test")
    assert [(d.lob_code, d.class_label) for d in out.drafts[0]] == [("code-a", "Row one")]
    assert out.rows == ((),) and out.counts["grid_section_rows_dropped"] == 1
    joined = LegendCandidate(1, "lob", None, False, JOINED, JOINED)
    got = queue([joined, legend(1)], out)
    assert [(c.kind, c.wording) for c in got] == [("legend", "Meaning one"), ("lob", "Column A"),
                                                  ("lob", "Column B")]  # fmt: skip


def _t2_pending() -> bool:
    try:
        tc.text_keys([], [])
        tc.check_page(page(1), None, TablesReading(), [], PageKeys(), tc.TextKeys(), CFG)
    except NotImplementedError:
        return True
    return False


@pytest.mark.skipif(_t2_pending(), reason="T2 check_page not implemented yet")
def test_end_to_end_text_key_cell() -> None:
    """The real point check on a tiny page: a text key "Y = Meaning one" printed on the page, and the
    model's cell "Y" under "Column A" in the row "Row one", printed where it says."""
    words = [
        word("Column", 200, 80, 34.0), word("A", 237, 80, 6.0),
        word("Row one", 40, 100, 41.0),  # one run: a label is placed only as a whole run (ADR 0055)
        word("Y", 218, 100, 6.0),
        word("Y", 60, 400, 6.0), word("=", 69, 400, 5.0),
        word("Meaning", 77, 400, 40.0), word("one", 120, 400, 18.0),
    ]  # fmt: skip
    d = doc(page(1, words))
    key = LegendCandidate(
        1, "legend", "Y", False, "Meaning one", "Y = Meaning one"
    )  # reader gave the token
    got = table_cells(d, {1: reading()}, [sec(1, "Row one")], [key], {}, CFG)
    assert [(c.label, c.header, c.wording) for c in got.cells[1]] == [
        ("Row one", "Column A", "Meaning one")
    ]
    assert table_counts(got.cells)["table_cell_hits"] == 1


def test_grid_rows_not_in_grid_literals_are_table_cells_reasons() -> None:
    """grid_rows lists the table reader's row/header refusals as literals (an import would be a
    cycle); a renamed reason in table_cells must fail here, not silently drop rows."""
    from core.enrichment import grid_rows

    assert set(grid_rows._TABLE_NOT_IN_GRID) <= set(tc.REASONS)
