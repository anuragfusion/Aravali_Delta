"""The vision reader's general reading (ADR 0038): rows named by a group and a label, a mark that is not
in the legend, a cell with several marks, a page with no legend. Abstract tables only (CLAUDE.md s.8)."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from core.chunking.vision import (
    SYSTEM,
    LegendItem,
    PageReading,
    ReadRow,
    ReadTable,
    Unmapped,
    check_reading,
)
from tests.unit.pdf_builders import word
from tests.unit.test_vision import COLS, LEGEND, PAGE

pytestmark = pytest.mark.unit
G_PAGE = replace(
    PAGE,
    words=PAGE.words + (word("Group One", 10, 20), word("Group Two", 10, 40), word("except Row 2", 10, 60)),
)  # fmt: skip


def read(rows: list[ReadRow], legend: list[LegendItem] | None = None) -> PageReading:
    return PageReading(
        legend=LEGEND if legend is None else legend,
        tables=[ReadTable(title="Sample Table", columns=COLS, rows=rows)],
    )


def test_a_group_the_page_shows_is_part_of_the_statement_text_and_not_of_an_ordinary_label() -> (
    None
):
    r = check_reading(
        read([ReadRow(group=["Group One"], label="Row 1", values=["Yes", None])]), G_PAGE
    )
    (s,) = r.statements
    assert s.text == "Sample Table - Group One - Row 1 - Column A: Yes."
    assert s.row == "Row 1" and not r.rejected


def test_a_label_that_only_qualifies_its_group_is_read_with_it() -> None:
    row = ReadRow(group=["Group One"], label="except Row 2", values=["No", None])
    (s,) = check_reading(read([row]), G_PAGE).statements
    assert s.row == "Group One except Row 2"  # the same string the deterministic reader gives


def test_a_group_the_page_does_not_show_drops_the_row_and_names_it() -> None:
    row = ReadRow(group=["Group Nine"], label="Row 1", values=["Yes", "Yes"])
    r = check_reading(read([row]), G_PAGE)
    assert r.statements == ()
    assert any("Group Nine" in x.what and "not on the page" in x.reason for x in r.rejected)


def test_the_same_label_under_two_groups_is_not_a_repeated_row() -> None:
    rows = [
        ReadRow(group=["Group One"], label="Row 1", values=["Yes", None]),
        ReadRow(group=["Group Two"], label="Row 1", values=["No", None]),
    ]
    r = check_reading(read(rows), G_PAGE)
    assert len(r.statements) == 2 and not r.rejected


def test_the_same_group_and_label_twice_is_still_a_repeated_row() -> None:
    row = ReadRow(group=["Group One"], label="Row 1", values=["Yes", None])
    r = check_reading(read([row, row]), G_PAGE)
    assert r.statements == () and any("repeat" in x.reason for x in r.rejected)


def test_a_mark_not_in_the_legend_is_reported_as_unmapped_not_as_blank_and_not_as_a_statement() -> (
    None
):
    row = ReadRow(label="Row 1", values=[Unmapped(unmapped="grey triangle"), None])
    r = check_reading(read([row]), G_PAGE)
    assert r.statements == () and r.rejected == ()
    assert [(u.row, u.column, u.description) for u in r.unmapped] == [
        ("Row 1", "Column A", "grey triangle")
    ]


def test_a_blank_cell_is_neither_a_statement_nor_unmapped() -> None:
    r = check_reading(read([ReadRow(label="Row 1", values=[None, None])]), G_PAGE)
    assert r.statements == () and r.unmapped == () and r.rejected == ()


def test_a_cell_with_two_marks_keeps_both() -> None:
    (s,) = check_reading(
        read([ReadRow(label="Row 1", values=[["Yes", "No"], None])]), G_PAGE
    ).statements
    assert s.value == "Yes / No" and s.text.endswith("Column A: Yes / No.")


def test_a_list_of_one_mark_is_the_same_as_the_mark() -> None:
    (s,) = check_reading(read([ReadRow(label="Row 1", values=[["Yes"], None])]), G_PAGE).statements
    assert s.value == "Yes"


def test_a_cell_with_a_mark_that_is_not_in_the_legend_among_two_is_rejected_whole() -> None:
    row = ReadRow(label="Row 1", values=[["Yes", "Maybe"], None])
    r = check_reading(read([row]), G_PAGE)
    assert r.statements == () and r.rejected  # never half a cell


def test_a_page_with_no_legend_makes_no_statement_and_says_so() -> None:
    r = check_reading(read([ReadRow(label="Row 1", values=["Yes", "No"])], legend=[]), G_PAGE)
    assert r.statements == () and r.legend_missing
    assert "vision_legend_missing" in [f.code for f in r.findings]


def test_a_legend_the_page_does_not_print_is_no_legend() -> None:
    made_up = [LegendItem(key="Q", meaning="Wholly invented wording")]
    r = check_reading(read([ReadRow(label="Row 1", values=["Yes", None])], legend=made_up), G_PAGE)
    assert r.statements == () and r.legend_missing


def test_a_page_of_blank_cells_has_nothing_to_map_so_no_legend_is_not_missing() -> None:
    r = check_reading(read([ReadRow(label="Row 1", values=[None, None])], legend=[]), G_PAGE)
    assert not r.legend_missing and "vision_legend_missing" not in [f.code for f in r.findings]


def test_a_value_object_that_is_not_unmapped_is_off_schema() -> None:
    with pytest.raises(ValidationError):
        ReadRow.model_validate({"label": "Row 1", "values": [{"meaning": "Yes"}, None]})
    with pytest.raises(ValidationError):
        Unmapped.model_validate({"unmapped": "x", "guess": "Yes"})


def test_the_prompt_says_what_to_do_in_the_four_cases_a_page_can_put_it_in() -> None:
    for need in (
        '"unmapped"',  # a mark that is not in the legend
        "more than one mark",  # a cell with several
        '"legend": []',  # a page with no legend
        "exactly one entry per column",
        "`group`",
    ):
        assert need in SYSTEM, need


def test_the_prompt_example_names_no_carrier_class_or_line() -> None:
    for word_ in ("Roofing", "Preferred", "Bakeries", "Target classes", "GL", "WC"):
        assert word_ not in SYSTEM, word_
