"""Code checks on a model's pointing (combined reading trial, plan 2026-12-13). Synthetic geometry and words
("Alpha", "Row A"), never carrier content: what is tested is the geometry, not a domain fact."""

from typing import Any

import pytest

from core.models.blocks import BBox
from core.parsing.page_index import Mark, PageIndex, Run
from core.parsing.structure_agree import agree
from core.parsing.structure_check import check_structure
from core.parsing.structure_schema import PageStructure
from core.parsing.structure_types import Heading

pytestmark = pytest.mark.unit
TICK, CROSS = "shape:10x7:1:-:777777", "shape:9x9:1:-:777777"


def index(
    runs: list[tuple[str, float, float]], marks: list[tuple[float, float, str]] = ()
) -> PageIndex:  # type: ignore[assignment]
    rs = tuple(
        Run(f"T{i}", t, BBox(x, y, x + 60, y + 10), False, 0.0)
        for i, (t, x, y) in enumerate(runs, 1)
    )
    ms = tuple(
        Mark(f"M{i}", BBox(x, y, x + 9, y + 8), sig) for i, (x, y, sig) in enumerate(marks, 1)
    )
    return PageIndex(1, 600.0, 800.0, 0.0, rs, ms)


def read(**kw: Any) -> PageStructure:
    return PageStructure.model_validate(kw)


H1 = {"H1": Heading("H1", 1, None, 1, ("T1",))}
TWO_COLUMNS = [("Head", 100, 80), ("Alpha one", 100, 100), ("Beta one", 250, 100),
               ("Alpha two", 100, 112), ("Beta two", 250, 112)]  # fmt: skip


def test_an_unknown_id_is_rejected() -> None:
    got = check_structure(
        index(TWO_COLUMNS), read(paragraphs=[{"parent": "H1", "runs": ["T9"]}]), H1
    )
    assert got.items == () and got.rejected[0].reason.startswith("no such run")


def test_a_wrapped_item_flows_and_an_item_joined_across_columns_does_not() -> None:
    got = check_structure(
        index(TWO_COLUMNS),
        read(lists=[{"parent": "H1", "items": [["T2", "T4"], ["T3", "T5"], ["T2", "T3"]]}]),
        H1,
    )
    assert [i.runs for i in got.items] == [("T2", "T4"), ("T3", "T5")]
    bad = read(lists=[{"parent": "H1", "items": [["T2", "T3"]]}])
    assert check_structure(index(TWO_COLUMNS), bad, H1).rejected[0].reason == "runs do not flow"


def test_a_run_is_used_once() -> None:
    got = check_structure(
        index(TWO_COLUMNS),
        read(paragraphs=[{"parent": "H1", "runs": ["T2"]}, {"parent": "H1", "runs": ["T2", "T4"]}]),
        H1,
    )
    assert [i.runs for i in got.items] == [("T2",)]
    assert got.rejected[0].reason == "run used twice"


def test_content_above_its_heading_is_rejected() -> None:
    rs = [("Above", 100, 50), ("Heading", 100, 80)]
    heads = read(
        headings=[{"id": "N1", "level": 2, "parent": None, "runs": ["T2"]}],
        paragraphs=[{"parent": "N1", "runs": ["T1"]}],
    )
    got = check_structure(index(rs), heads, {})
    assert got.items == () and got.rejected[0].reason == "content above its heading"
    assert got.headings[0].id == "p1:N1"


def test_unused_runs_are_listed() -> None:
    got = check_structure(
        index(TWO_COLUMNS), read(paragraphs=[{"parent": "H1", "runs": ["T2", "T4"]}]), H1
    )
    assert got.unused == ("T3", "T5")  # T1 is the outline's heading


GRID = [("Low", 100, 80), ("Mid", 200, 80), ("High", 300, 80),
        ("Row A", 20, 100), ("a1", 100, 100), ("a3", 300, 100),
        ("Row B", 20, 130), ("b2", 200, 130)]  # fmt: skip


def _grid(cells_a: list[dict[str, Any]], scale: dict[str, Any] | None = None) -> PageStructure:
    cols = [{"header": ["T1"]}, {"header": ["T2"]}, {"header": ["T3"]}]
    rows = [
        {"label": ["T4"], "cells": cells_a},
        {"label": ["T7"], "cells": [{}, {"runs": ["T8"]}, {}]},
    ]
    return read(tables=[{"parent": None, "columns": cols, "rows": rows, "scale": scale}])


def test_a_cell_read_into_the_wrong_column_is_dropped() -> None:
    got = check_structure(index(GRID), _grid([{"runs": ["T5"]}, {"runs": ["T6"]}, {}]), {})
    row_a = got.items[0]
    assert [(c.column, c.runs) for c in row_a.cells] == [(0, ("T5",))]
    assert any(r.reason == "cell sits in another column" for r in got.rejected)


def test_a_scale_gives_each_column_its_step() -> None:
    scale = {"start": ["T1"], "end": ["T3"], "first": 0, "last": 2}
    got = check_structure(index(GRID), _grid([{"runs": ["T5"]}, {}, {"runs": ["T6"]}], scale), {})
    sc = got.tables[0].scale
    assert sc is not None and sc.step(1) == (2, 3) and sc.step(2) == (3, 3)


def test_a_scale_whose_end_label_is_over_another_column_is_dropped() -> None:
    scale = {"start": ["T1"], "end": ["T3"], "first": 0, "last": 1}
    got = check_structure(index(GRID), _grid([{"runs": ["T5"]}, {}, {"runs": ["T6"]}], scale), {})
    assert got.tables[0].scale is None and any(r.what == "scale" for r in got.rejected)


def test_overlapping_rows_are_rejected() -> None:
    rs = [("Col", 100, 80), ("Row A", 20, 100), ("Row B", 20, 104), ("x", 100, 100)]
    t = read(tables=[{"columns": [{"header": ["T1"]}], "rows": [
        {"label": ["T2"], "cells": [{"runs": ["T4"]}]}, {"label": ["T3"], "cells": [{}]}]}])  # fmt: skip
    got = check_structure(index(rs), t, {})
    assert [i.runs for i in got.items] == [("T2",)]
    assert any(r.reason == "rows overlap" for r in got.rejected)


MARK_ROWS = [("Yes", 400, 20), ("No", 460, 20), ("Line 1", 100, 80), ("Line 2", 200, 80),
             ("Row A", 20, 100), ("Row B", 20, 130), ("Row C", 20, 160)]  # fmt: skip


def _marked(keys: list[list[str | None]], k2: str = "T2") -> PageStructure:
    rows = [
        {"label": [f"T{5 + i}"], "cells": [{"key": k} if k else {} for k in ks]}
        for i, ks in enumerate(keys)
    ]
    return read(key=[{"id": "K1", "label": ["T1"]}, {"id": "K2", "label": [k2]}],
                tables=[{"columns": [{"header": ["T3"]}, {"header": ["T4"]}], "rows": rows}])  # fmt: skip


def _drawn(sigs: list[list[str | None]]) -> list[tuple[float, float, str]]:
    return [
        (125.0 + 100 * c, 101.0 + 30 * r, s)
        for r, row in enumerate(sigs)
        for c, s in enumerate(row)
        if s
    ]


def test_a_mark_is_kept_when_it_is_drawn_in_its_cell_and_matches_its_key() -> None:
    drawn = _drawn([[TICK, CROSS], [TICK, TICK], [CROSS, TICK]])
    got = check_structure(
        index(MARK_ROWS, drawn), _marked([["K1", "K2"], ["K1", "K1"], ["K2", "K1"]]), {}
    )
    assert [[c.key for c in i.cells] for i in got.items] == [
        [("T1",), ("T2",)],
        [("T1",), ("T1",)],
        [("T2",), ("T1",)],
    ]


def test_a_cell_whose_drawing_differs_from_its_key_is_dropped() -> None:
    drawn = _drawn([[TICK, CROSS], [TICK, TICK], [CROSS, TICK]])
    got = check_structure(
        index(MARK_ROWS, drawn), _marked([["K1", "K2"], ["K1", "K1"], ["K1", "K1"]]), {}
    )
    assert [c.column for c in got.items[2].cells] == [1]
    assert any(r.reason == "drawing differs from the others with this key" for r in got.rejected)


def test_a_cell_read_as_marked_with_nothing_drawn_is_dropped() -> None:
    drawn = _drawn([[TICK, None], [TICK, TICK], [CROSS, TICK]])
    got = check_structure(
        index(MARK_ROWS, drawn), _marked([["K1", "K2"], ["K1", "K1"], ["K2", "K1"]]), {}
    )
    assert [c.column for c in got.items[0].cells] == [0]
    assert any(r.reason == "no mark drawn in the cell" for r in got.rejected)


def test_a_cell_read_as_blank_with_a_drawing_rejects_the_row() -> None:
    drawn = _drawn([[TICK, CROSS], [TICK, TICK], [CROSS, TICK]])
    got = check_structure(
        index(MARK_ROWS, drawn), _marked([["K1", None], ["K1", "K1"], ["K2", "K1"]]), {}
    )
    assert [i.runs for i in got.items] == [("T6",), ("T7",)]
    assert any(r.reason == "a drawing in a cell read as blank" for r in got.rejected)


def test_two_key_entries_drawn_alike_prove_nothing() -> None:
    drawn = _drawn([[TICK, TICK], [TICK, TICK], [TICK, TICK]])
    got = check_structure(
        index(MARK_ROWS, drawn), _marked([["K1", "K2"], ["K1", "K2"], ["K2", "K1"]]), {}
    )
    assert all(c.key is None for i in got.items for c in i.cells) or all(
        not i.cells for i in got.items
    )
    assert any(r.reason == "two key entries share one drawing" for r in got.rejected)


def test_a_place_needs_real_evidence_runs() -> None:
    p = read(places=[{"names": ["TX"], "effect": "restricted", "evidence": ["T2"], "governs": ["T2"]},
                     {"names": ["TX"], "effect": "excluded", "evidence": ["T99"], "governs": []}])  # fmt: skip
    got = check_structure(index(TWO_COLUMNS), p, H1)
    assert [pl.effect for pl in got.places] == ["restricted"]


def test_agree_keeps_only_what_both_readers_placed_alike() -> None:
    a = read(
        lists=[{"parent": "H1", "items": [["T2", "T4"]]}],
        paragraphs=[{"parent": "H1", "runs": ["T3", "T5"]}],
    )
    b = read(lists=[{"parent": "H1", "items": [["T2", "T4"]]}],
             headings=[{"id": "N1", "level": 2, "parent": "H1", "runs": ["T3"]}], paragraphs=[{"parent": "N1", "runs": ["T5"]}])  # fmt: skip
    ix = index(TWO_COLUMNS)
    both = agree(check_structure(ix, a, H1), check_structure(ix, b, H1))
    assert [i.runs for i in both.items] == [("T2", "T4")]
    assert both.unused == ("T3", "T5")


def test_agree_keeps_the_cells_both_readers_read_alike() -> None:
    ix = index(GRID)
    a = check_structure(ix, _grid([{"runs": ["T5"]}, {}, {"runs": ["T6"]}]), {})
    b = check_structure(ix, _grid([{"runs": ["T5"]}, {}, {}]), {})
    rows = {i.runs: i for i in agree(a, b).items}
    assert [(c.column, c.runs) for c in rows[("T4",)].cells] == [(0, ("T5",))]
    assert [(c.column, c.runs) for c in rows[("T7",)].cells] == [(1, ("T8",))]


def test_a_page_heading_that_is_the_outlines_heading_is_reused_not_rejected() -> None:
    p = read(
        headings=[{"id": "N1", "level": 1, "parent": None, "runs": ["T1"]}],
        paragraphs=[{"parent": "N1", "runs": ["T2", "T4"]}],
    )
    got = check_structure(index(TWO_COLUMNS), p, H1)
    assert got.headings == () and got.rejected == ()
    assert [(i.parent, i.runs) for i in got.items] == [("H1", ("T2", "T4"))]


def test_an_outline_heading_the_page_reads_as_content_is_demoted() -> None:
    p = read(lists=[{"parent": None, "items": [["T1"], ["T2", "T4"]]}])
    got = check_structure(index(TWO_COLUMNS), p, H1)
    assert got.demoted == ("H1",)
    assert [i.runs for i in got.items] == [("T1",), ("T2", "T4")]


def test_a_run_listed_twice_in_one_item_is_rejected_not_a_crash() -> None:
    got = check_structure(
        index(TWO_COLUMNS), read(paragraphs=[{"parent": "H1", "runs": ["T2", "T2"]}]), H1
    )
    assert got.items == () and got.rejected[0].reason == "run used twice"
