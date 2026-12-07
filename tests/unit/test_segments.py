"""A second row-axis column: bold segment names, vertically centred on their group, with a short rule
between groups that stops before the row labels (Chubb's "Segment | Business Type", ADR 0036).
Abstract tables only: nothing here is a claim about any carrier (CLAUDE.md section 8)."""

from dataclasses import replace

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import analyse
from core.models.blocks import Line, Page
from tests.unit.pdf_builders import (
    COL_X0,
    COLS,
    GREEN,
    ROW_DY,
    ROW_Y0,
    Spec,
    doc,
    page,
    word,
)

pytestmark = pytest.mark.unit
LABELS = [
    "Item 1", "Item 2", "Item 3", "Item 4", "Item 5",
    "except Item 6", "Item 7", "excluding Item 8",
]  # fmt: skip
# (first row, segment text lines): rows 0-2, 3-4, 5, 6-7: unequal groups, one of a single row
GROUPS = [(0, ["Group A"]), (3, ["Group B"]), (5, ["Group C"]), (6, ["Group D", "Part Two"])]
END = len(LABELS)
SEG_X, SEG_RULE_X1 = 15.0, 54.0  # the segment column sits well left of the labels at x=60


def y_of(row: float) -> float:
    return ROW_Y0 + ROW_DY * row


def seg_page(
    groups: list[tuple[int, list[str]]] = GROUPS,
    rule_x: tuple[float, float] | None = (10.0, SEG_RULE_X1),
    extra: tuple[Line, ...] = (),
) -> Page:
    spec = Spec(rows=LABELS, cols=COLS, marks={(r, c): GREEN for r in range(END) for c in range(3)})
    p = page(1, spec)
    starts = [g[0] for g in groups] + [END]
    words, lines = [], list(extra)
    for (first, text), nxt in zip(groups, starts[1:], strict=True):
        centre = (y_of(first) + y_of(nxt)) / 2 - ROW_DY / 2
        for k, t in enumerate(text):
            dy = (k - (len(text) - 1) / 2) * 12.0
            words.append(word(t, SEG_X, centre + dy - 5, 40.0, 10.0, bold=True))
    if rule_x:
        for s in starts:
            y = y_of(s) - ROW_DY / 2
            lines.append(Line(rule_x[0], y, rule_x[1], y))
    return replace(p, words=p.words + tuple(words), lines=p.lines + tuple(lines))


def rows_of(p: Page):  # type: ignore[no-untyped-def]
    a = analyse(doc(p))
    assert a.report.codes("error") == [], a.report.codes("error")
    return a, a.matrices[0].rows


def test_every_row_gets_the_segment_whose_rules_enclose_it() -> None:
    _, rows = rows_of(seg_page())
    assert [r.section for r in rows] == (
        ["Group A"] * 3 + ["Group B"] * 2 + ["Group C"] + ["Group D Part Two"] * 2
    )


def test_a_segment_name_on_two_lines_is_read_in_order() -> None:
    _, rows = rows_of(seg_page())
    assert rows[6].section == rows[7].section == "Group D Part Two"


def test_the_row_labels_are_still_the_second_column() -> None:
    _, rows = rows_of(seg_page())
    assert [r.label for r in rows] == LABELS


def test_without_the_segment_rules_no_row_is_given_a_segment() -> None:
    _, rows = rows_of(seg_page(rule_x=None))
    assert [r.section for r in rows] == [""] * END


def test_a_single_rule_is_not_a_set_of_groups() -> None:
    one = seg_page(groups=[(0, ["Group A"])])
    _, rows = rows_of(one)
    assert [r.section for r in rows] == [""] * END


def test_a_rule_that_runs_across_the_whole_table_is_not_a_segment_boundary() -> None:
    wide = (
        10.0,
        COL_X0 + 100.0,
    )  # starts in the segment column but does not stop before the labels
    _, rows = rows_of(seg_page(rule_x=wide))
    assert [r.section for r in rows] == [""] * END


def test_a_heading_the_table_already_has_is_not_overwritten() -> None:
    p = seg_page()
    heading = word("PRIMARY", 50.0, y_of(0) - 20.0, 40.0, 10.0, bold=True)
    _, rows = rows_of(replace(p, words=p.words + (heading,)))
    assert {r.section for r in rows} == {"PRIMARY"}


def test_the_segment_is_in_every_statement_text() -> None:
    a, _ = rows_of(seg_page())
    texts = [s.text for _, ss in a.statements for s in ss]
    assert texts and all(" - Group" in t for t in texts)
    assert any("Group C - except Item 6 - " in t for t in texts)


def test_a_label_that_only_qualifies_the_segment_is_read_with_it() -> None:
    a, _ = rows_of(seg_page())
    labels = {s.row_label for _, ss in a.statements for s in ss}
    assert "Group C except Item 6" in labels
    assert "Group D Part Two excluding Item 8" in labels


def test_an_ordinary_label_is_left_alone() -> None:
    a, _ = rows_of(seg_page())
    labels = {s.row_label for _, ss in a.statements for s in ss}
    assert {"Item 1", "Item 5", "Item 7"} <= labels
    assert not any(lab.startswith(("Group A Item", "Group B Item")) for lab in labels)


def test_a_qualifier_label_with_no_segment_is_unchanged() -> None:
    a, _ = rows_of(seg_page(rule_x=None))
    labels = {s.row_label for _, ss in a.statements for s in ss}
    assert "except Item 6" in labels and "excluding Item 8" in labels


def test_the_segment_never_enters_a_chunks_identity() -> None:
    d = doc(seg_page())
    chunks = [
        c for c in chunk_document(d, analyse(d), ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    ]  # fmt: skip
    assert len(chunks) == END
    assert not any("Group" in c.stable_path or "Group" in c.slot_key for c in chunks)
    assert any(c.cells and c.cells[0].row_label == "Group C except Item 6" for c in chunks)
