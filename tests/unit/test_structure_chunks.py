"""Chunks from a checked structure (combined reading trial, plan 2026-12-13): the text is the page's runs,
the path is the heading chain, and nothing unplaced is lost. Synthetic words."""

import pytest

from core.chunking.structure_chunks import chunks_from_structure
from core.models.blocks import BBox
from core.parsing.outline import Outline
from core.parsing.page_index import PageIndex, Run
from core.parsing.structure_types import Cell, Checked, Heading, Item, Scale, Table

pytestmark = pytest.mark.unit

WORDS = ["Guide part", "Low end", "High end", "Notes", "Row A", "a1", "a2", "a3", "Yes", "Sub part",
         "Item one", "Item two", "stray words", "more stray"]  # fmt: skip
PAGE = PageIndex(
    1,
    600.0,
    800.0,
    0.0,
    tuple(
        Run(f"T{i}", t, BBox(50, 20 * i, 150, 20 * i + 10), False, 0.0)
        for i, t in enumerate(WORDS, 1)
    ),
    (),
)
OUTLINE = Outline("appetite_guide", (), (), (Heading("H1", 1, None, 1, ("T1",)),))


def checked() -> Checked:
    table = Table("X1", "H1", (), (("T2",), (), ("T3",), ("T4",)), Scale(("T2",), ("T3",), 0, 2))
    row = Item("row", "X1", "H1", ("T5",), (), (Cell(0, ("T6",), None), Cell(1, ("T7",), None),
                                                Cell(2, ("T8",), None), Cell(3, (), ("T9",))))  # fmt: skip
    sub = Heading("p1:N1", 2, "H1", 1, ("T10",))
    items = (row, Item("item", "L1", "p1:N1", ("T11",)), Item("item", "L1", "p1:N1", ("T12",)))
    return Checked(1, (sub,), (table,), items, (), (), ("T13", "T14"), key={"K1": ("T9",)})


def test_a_row_names_each_value_by_its_column_or_its_step_on_the_scale() -> None:
    row = chunks_from_structure({1: PAGE}, OUTLINE, {1: checked()})[0]
    assert row.path == ("Guide part",) and row.kind == "row"
    assert row.text == ("Row A | Low end → High end, step 1 of 3: a1 | Low end → High end, step 2 of 3: a2"
                        " | Low end → High end, step 3 of 3: a3 | Notes: Yes")  # fmt: skip
    assert set(row.runs) >= {"T5", "T6", "T9"}


def test_a_list_is_one_chunk_under_its_full_heading_path() -> None:
    lst = chunks_from_structure({1: PAGE}, OUTLINE, {1: checked()})[1]
    assert (lst.path, lst.text, lst.heading) == (
        ("Guide part", "Sub part"),
        "Item one\nItem two",
        "p1:N1",
    )


def test_runs_nobody_placed_still_become_text() -> None:
    last = chunks_from_structure({1: PAGE}, OUTLINE, {1: checked()})[-1]
    assert (last.kind, last.text) == ("unplaced", "stray words\nmore stray")
