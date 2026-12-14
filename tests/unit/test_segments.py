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


# A headed segment column (ADR 0059): the column has its own header cell beside the column headers, each
# name sits at the TOP of its group (not centred), there are no rules in the column, the names need not be
# bold, and one name may cover every row of the page.
HEAD_Y = ROW_Y0 - 40.0  # the column headers' line in pdf_builders


def headed_page(
    groups: list[tuple[int, list[str]]] = GROUPS, header: bool = True, bold: bool = False
) -> Page:
    spec = Spec(rows=LABELS, cols=COLS, marks={(r, c): GREEN for r in range(END) for c in range(3)})
    p = page(1, spec)
    words = [word("Heading", SEG_X, HEAD_Y, 40.0, 10.0)] if header else []
    for first, text in groups:
        # the name's first line beside its first row, wrapped lines below it
        for k, t in enumerate(text):
            words.append(word(t, SEG_X, y_of(first) - 6 + 12.0 * k, 40.0, 10.0, bold=bold))
    return replace(p, words=p.words + tuple(words))


def test_a_headed_column_gives_each_name_to_its_rows_down_to_the_next_name() -> None:
    _, rows = rows_of(headed_page())
    assert [r.section for r in rows] == (
        ["Group A"] * 3 + ["Group B"] * 2 + ["Group C"] + ["Group D Part Two"] * 2
    )


def test_one_name_in_a_headed_column_covers_every_row() -> None:
    _, rows = rows_of(headed_page(groups=[(0, ["Group A", "Part Two"])]))
    assert [r.section for r in rows] == ["Group A Part Two"] * END


def test_bold_names_read_the_same_in_a_headed_column() -> None:
    _, plain = rows_of(headed_page())
    _, bold = rows_of(headed_page(bold=True))
    assert [r.section for r in plain] == [r.section for r in bold]


def test_names_beside_the_rows_without_a_header_cell_are_not_a_segment_column() -> None:
    _, rows = rows_of(headed_page(header=False))
    assert [r.section for r in rows] == [""] * END


def test_a_headed_column_whose_first_name_is_not_at_the_first_row_is_not_read() -> None:
    _, rows = rows_of(headed_page(groups=[(2, ["Group A"]), (5, ["Group B"])]))
    # the rows above the first name would be left without a group
    assert [r.section for r in rows] == [""] * END


def test_rules_and_centred_names_still_win_when_the_column_also_has_a_header() -> None:
    p = seg_page()
    header = word("Heading", SEG_X, HEAD_Y, 40.0, 10.0)
    _, rows = rows_of(replace(p, words=p.words + (header,)))
    assert [r.section for r in rows] == (
        ["Group A"] * 3 + ["Group B"] * 2 + ["Group C"] + ["Group D Part Two"] * 2
    )


def test_a_headed_column_leaves_the_row_labels_alone() -> None:
    _, rows = rows_of(headed_page())
    assert [r.label for r in rows] == LABELS


def test_a_headed_segment_reaches_the_text_and_never_the_identity() -> None:
    d = doc(headed_page())
    a = analyse(d)
    texts = [s.text for _, ss in a.statements for s in ss]
    assert texts and all(" - Group" in t for t in texts)
    chunks = [
        c
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    ]
    assert len(chunks) == END
    assert not any("Group" in c.stable_path or "Group" in c.slot_key for c in chunks)


def continued(number: int, header: bool = True) -> Page:
    """A continuation page: same columns, the headed column's cell present, no name in it."""
    spec = Spec(rows=LABELS, cols=COLS, marks={(r, c): GREEN for r in range(END) for c in range(3)})
    p = page(number, spec)
    extra = (word("Heading", SEG_X, HEAD_Y, 40.0, 10.0),) if header else ()
    return replace(p, words=p.words + extra)


def sections_by_page(*pages: Page) -> dict[int, list[str]]:
    a = analyse(doc(*pages))
    assert a.report.codes("error") == [], a.report.codes("error")
    return {m.page: [r.section for r in m.rows] for m in a.matrices}


def test_a_group_running_onto_the_next_page_keeps_its_name_there() -> None:
    got = sections_by_page(headed_page(), continued(2))
    assert got[2] == ["Group D Part Two"] * END  # the last group of page 1 continues


def test_a_next_page_without_the_header_cell_does_not_inherit_a_group() -> None:
    got = sections_by_page(headed_page(), continued(2, header=False))
    assert got[2] == [""] * END


def test_a_group_is_not_carried_over_a_gap_of_pages() -> None:
    got = sections_by_page(headed_page(), continued(3))
    assert got[3] == [""] * END


def test_a_ruled_segment_column_is_not_carried_to_the_next_page() -> None:
    got = sections_by_page(seg_page(), continued(2))
    assert got[2] == [""] * END  # only the headed layout prints a group once and runs it on


def test_a_headed_column_with_a_name_on_every_row_is_not_a_segment_column() -> None:
    # a second label column (a description beside a code), not groups: segments group rows
    every = [(r, [f"Name {r}"]) for r in range(END)]
    _, rows = rows_of(headed_page(groups=every))
    assert [r.section for r in rows] == [""] * END
    assert [r.label for r in rows] == LABELS


def test_a_page_after_a_column_of_per_row_names_inherits_nothing() -> None:
    every = [(r, [f"Name {r}"]) for r in range(END)]
    got = sections_by_page(headed_page(groups=every), continued(2))
    assert got[2] == [""] * END


def test_a_group_whose_name_is_printed_again_on_each_of_its_rows_is_one_group() -> None:
    """The name on every row, repeated (ADR 0061): consecutive rows with the same name are one group."""
    names = ["Group A"] * 3 + ["Group B"] * 2 + ["Group C"] + ["Group D"] * 2
    _, rows = rows_of(headed_page(groups=[(r, [n]) for r, n in enumerate(names)]))
    assert [r.section for r in rows] == names
    assert [r.label for r in rows] == LABELS


def test_a_headed_column_with_names_on_most_rows_is_not_a_segment_column() -> None:
    # a description column whose wrapped lines leave a few rows without a line of their own
    most = [(r, [f"Name {r}"]) for r in (0, 1, 2, 4, 5, 6)]
    _, rows = rows_of(headed_page(groups=most))
    assert [r.section for r in rows] == [""] * END
