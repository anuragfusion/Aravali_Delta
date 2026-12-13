"""The outline pass and the neighbour checks (combined reading trial, plan 2026-12-13). Synthetic runs."""

import pytest

from core.models.blocks import BBox
from core.parsing.outline import build_outline, heading_texts, page_context, render_outline_input
from core.parsing.page_index import PageIndex, Run
from core.parsing.structure_context import check_context
from core.parsing.structure_schema import OutlineReading
from core.parsing.structure_types import Checked, Heading, Item

pytestmark = pytest.mark.unit


def pg(n: int, runs: list[tuple[str, float, float, bool, float]]) -> PageIndex:
    rs = tuple(
        Run(f"T{i}", t, BBox(x, y, x + 80, y + h), b, 0.0)
        for i, (t, x, y, b, h) in enumerate(runs, 1)
    )
    return PageIndex(n, 600.0, 800.0, 0.0, rs, ())


def outline_read(**kw: object) -> OutlineReading:
    return OutlineReading.model_validate(kw)


P1 = pg(
    1,
    [
        ("Guide Title", 50, 40, True, 20),
        ("Section A", 50, 100, True, 14),
        ("body", 50, 120, False, 10),
    ],
)
P2 = pg(
    2,
    [
        ("Guide Title", 50, 40, True, 20),
        ("Part A.1", 50, 100, True, 12),
        ("body", 50, 120, False, 10),
    ],
)
P3 = pg(3, [("Guide Title", 50, 40, True, 20), ("Section B", 50, 100, True, 14)])


def test_the_outline_links_headings_and_drops_a_running_header() -> None:
    read = outline_read(document_kind="appetite_guide", title=["p1:T1"],
                        headings=[{"runs": [f"p{n}:T1"], "level": 1} for n in (1, 2, 3)]
                        + [{"runs": ["p1:T2"], "level": 2}, {"runs": ["p2:T2"], "level": 3}, {"runs": ["p3:T2"], "level": 2},
                           {"runs": ["p9:T1"], "level": 1}])  # fmt: skip
    got = build_outline([P1, P2, P3], read)
    assert [(h.id, h.page, h.level, h.parent) for h in got.headings] == [
        ("H1", 1, 2, None), ("H2", 2, 3, "H1"), ("H3", 3, 2, None)]  # fmt: skip
    assert {r.reason.split(":")[0] for r in got.rejected} == {
        "no such run, or runs that do not flow",
        "repeats on 3+ pages",
    }
    assert got.kind == "appetite_guide" and got.title == ((1, "T1"),)


def test_a_page_reader_is_told_what_is_open_at_its_top() -> None:
    read = outline_read(
        headings=[
            {"runs": ["p1:T2"], "level": 2},
            {"runs": ["p2:T2"], "level": 3},
            {"runs": ["p3:T2"], "level": 2},
        ]
    )
    got = build_outline([P1, P2, P3], read)
    ctx = page_context(got, P3, heading_texts(got, [P1, P2, P3]))
    assert ctx.splitlines() == ["Open at the top of this page: H1 Section A > H2 Part A.1",
                                "H3 = T2 (level 2, under none)"]  # fmt: skip
    assert "p1:T2 h14 b | Section A" in render_outline_input([P1])


def test_an_item_with_a_nearer_heading_above_it_is_flagged() -> None:
    page = pg(
        1, [("Top", 50, 40, True, 14), ("Sub", 50, 100, True, 12), ("text", 50, 120, False, 10)]
    )
    outline = (Heading("H1", 1, None, 1, ("T1",)),)
    sub = Heading("p1:N1", 2, "H1", 1, ("T2",))
    placed_high = Checked(1, (sub,), (), (Item("paragraph", "P1", "H1", ("T3",)),), (), (), ())
    placed_right = Checked(1, (sub,), (), (Item("paragraph", "P1", "p1:N1", ("T3",)),), (), (), ())
    assert [f.reason for f in check_context(page, outline, placed_high)] == [
        "a nearer heading sits above it"
    ]
    assert check_context(page, outline, placed_right) == ()


def test_a_heading_styled_unlike_its_level_is_flagged() -> None:
    page = pg(
        1,
        [
            ("A", 50, 40, True, 14),
            ("B", 50, 100, True, 14),
            ("C", 50, 160, True, 14),
            ("D", 50, 220, False, 10),
        ],
    )
    heads = tuple(Heading(f"H{i}", 1, None, 1, (f"T{i}",)) for i in range(1, 5))
    flags = check_context(page, heads, Checked(1, (), (), (), (), (), ()))
    assert [(f.what, f.reason) for f in flags] == [("heading H4", "styled unlike its level")]


def test_a_heading_printed_as_two_runs_keeps_both() -> None:
    page = pg(1, [("Specialty Classes", 50, 100, True, 14), ("(Cont.)", 135, 100, True, 14)])
    got = build_outline([page], outline_read(headings=[{"runs": ["p1:T1", "p1:T2"], "level": 1}]))
    assert got.headings[0].runs == ("T1", "T2")
    assert heading_texts(got, [page]) == {"H1": "Specialty Classes (Cont.)"}
