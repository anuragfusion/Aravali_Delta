"""Chunks from a checked structure (combined reading trial, plan 2026-12-13): the text is the page's runs,
the path is the heading chain, and nothing unplaced is lost. Synthetic words."""

from collections import Counter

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


def test_reading_chunks_keep_the_better_checked_read_and_say_where_they_come_from() -> None:
    from core.chunking.structure_chunks import reading_chunks
    from core.parsing.readings import Readings
    from core.parsing.structure_schema import PageStructure

    rows = {"tables": [], "lists": [{"parent": None, "items": [["T11"], ["T12"]]}]}
    worse = PageStructure.model_validate({"lists": [{"parent": None, "items": [["T11"]]}]})
    better = PageStructure.model_validate(rows)
    readings = Readings("r123", {1: PAGE}, OUTLINE, {1: (worse, better)})
    got = reading_chunks(readings, "carrier_published")
    lists = [c for c in got if c.chunk_kind == "list"]
    assert [c.text for c in lists] == ["Item one\nItem two"]
    one = lists[0]
    assert one.slot_key.startswith("reading|") and one.display_path.startswith("Model reading p1 ›")
    assert (
        one.reader_version == "r123"
        and one.page_start == 1
        and one.authority_type == "carrier_published"
    )
    assert reading_chunks(readings, "carrier_published") == got  # same readings, same chunks
    assert all(c.chunk_kind in ("table_row", "list", "prose") for c in got)


def test_two_long_paths_cut_to_the_same_slug_get_their_own_slots() -> None:
    from core.chunking.structure_chunks import ReadChunk, _incoming

    long = "Section " + "x" * 120
    seen: Counter[str] = Counter()
    a = _incoming(
        ReadChunk(1, (long + " A",), "first", "list", "L1", ("T1",), None), "r1", "cp", seen
    )
    b = _incoming(
        ReadChunk(1, (long + " B",), "first", "list", "L2", ("T2",), None), "r1", "cp", seen
    )
    assert a is not None and b is not None and a.slot_key != b.slot_key


def test_a_reading_chunk_is_searched_under_its_heading_path_alone() -> None:
    """Measured 2026-12-13: a stable path of 'Model reading › … › kind:first-line' in the embedding and
    lexical text cost 1 to 3 points of Recall@5; the heading path alone, as rule chunks have, does not."""
    from core.chunking.structure_chunks import READING_FORMAT, ReadChunk, _incoming

    seen: Counter[str] = Counter()
    rc = ReadChunk(3, ("Guide part", "Sub part"), "Row A | Col: x", "row", "X1", ("T1",), None)
    got = _incoming(rc, "r1", "cp", seen)
    assert got is not None and got.stable_path == "Guide part > Sub part"
    assert got.display_path == "Model reading p3 › Guide part › Sub part"
    assert got.slot_key.startswith("reading|") and "row" in got.slot_key and "row-a" in got.slot_key
    bare = _incoming(
        ReadChunk(1, (), "Loose words", "unplaced", "U", ("T2",), None), "r1", "cp", seen
    )
    assert bare is not None and bare.stable_path == "Page"
    assert READING_FORMAT
