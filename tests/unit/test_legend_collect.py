"""The legend wordings a document prints, for ADR 0050 (W1). Obviously fictitious labels."""

import pytest

from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.legend_collect import collect_legend_candidates
from core.models.appetite import Cell
from core.models.blocks import BBox
from core.models.ingest import IncomingChunk
from core.models.tables import Legend, LegendEntry

pytestmark = pytest.mark.unit
BOX = BBox(0, 0, 1, 1)


def cell(meaning: str, page: int = 2) -> Cell:
    return Cell("row-1", "col-1", meaning, f"row-1: {meaning}.", page)


def chunk(*cells: Cell) -> IncomingChunk:
    return IncomingChunk(
        "h", "s", "p", "d", 0, "t", 1, "table_row", "carrier_published", cells=cells
    )


def legend(
    *entries: LegendEntry, glyphs: tuple[tuple[str, str], ...] = (), page: int = 1
) -> Legend:
    return Legend(page, entries, glyphs)


def test_every_distinct_cell_meaning_appears_once() -> None:
    got = collect_legend_candidates(
        [chunk(cell("label-a"), cell("label-b")), chunk(cell("label-a"), cell("label-a", 3))], []
    )
    assert [(c.wording, c.page) for c in got] == [("label-a", 2), ("label-b", 2)]
    assert all(c.kind == "legend" and c.mark is None and not c.mark_is_hint for c in got)
    assert all(c.evidence == c.wording for c in got)


def test_a_composed_both_marks_meaning_is_never_a_wording() -> None:
    both = "Both marks are shown: label-a; label-b"
    got = collect_legend_candidates([chunk(cell(both), cell("label-a"))], [])
    assert [c.wording for c in got] == ["label-a"]


def test_glyph_modifiers_are_not_entries() -> None:
    lg = legend(LegendEntry("", "label-a", BOX, "A"), glyphs=(("+", "modifier-x"), ("*", "m-y")))
    got = collect_legend_candidates([], [lg])
    assert got == (LegendCandidate(1, "legend", "A", False, "label-a", "label-a"),)


def test_a_symbol_is_the_mark_and_a_swatch_has_none() -> None:
    lg = legend(LegendEntry("", "label-a", BOX, "A"), LegendEntry("00ff00", "label-b", BOX))
    got = collect_legend_candidates([], [lg])
    assert [(c.mark, c.wording, c.page) for c in got] == [("A", "label-a", 1), (None, "label-b", 1)]


def test_a_legend_printed_on_two_pages_is_one_entry_per_page() -> None:
    e = LegendEntry("00ff00", "label-b", BOX)
    got = collect_legend_candidates([], [legend(e, page=1), legend(e, page=1), legend(e, page=4)])
    assert [c.page for c in got] == [1, 4]


def test_a_cell_meaning_the_legend_already_prints_is_not_added_again() -> None:
    lg = legend(LegendEntry("00ff00", "label-b", BOX))
    got = collect_legend_candidates([chunk(cell("label-b"), cell("label-c"))], [lg])
    assert [c.wording for c in got] == ["label-b", "label-c"]
