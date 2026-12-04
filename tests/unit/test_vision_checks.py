"""A code check the bake-off showed a reader needs (docs/verify.md, 2026-12-04): a table whose row
labels repeat is a segment used as a row. The label check alone passed it, because the label is real.

Measured on the 288 bake-off calls: it fired on 7 of 58 poor readings and on 0 of 71 good ones. A second
check, "a legend meaning must be on the page as printed", was tried and NOT kept: 3 of the real legend
entries it would drop are wrapped across lines (Chubb "Qualified - Each Risk Considered On its Merits",
"Contact your underwriter", Travelers "STAND-ALONE E&O AVAILABLE THROUGH BOND & SPECIALTY"), with 7 to 17
other words between their words in reading order, while the invented CNA "Not available" had 1."""

import pytest

from core.chunking.vision import (
    LegendItem,
    PageReading,
    ReadRow,
    ReadTable,
    check_reading,
    norm,
)
from core.chunking.vision_checks import repeated_labels
from tests.unit.pdf_builders import key_line, text_page

pytestmark = pytest.mark.unit

ROWS, COLS = ["Row 1", "Row 2", "Row 3"], ["Column A", "Column B"]
PAGE = text_page(1, ROWS, COLS, {(0, 0): "Y"}, key=[key_line("Key: Y=Yes N=No")])
LEGEND = [LegendItem(key="Y", meaning="Yes"), LegendItem(key="N", meaning="No")]


def table(*labels: str) -> PageReading:
    rows = [ReadRow(label=x, values=["Yes", "No"]) for x in labels]
    return PageReading(legend=LEGEND, tables=[ReadTable(title="T", columns=COLS, rows=rows)])


def test_a_table_with_a_repeated_row_label_is_refused_whole() -> None:
    """A segment ("Professional Services") read as the row would widen one class's appetite to the
    whole segment: every statement from that table is dropped, not just the second one."""
    r = check_reading(table("Row 1", "Row 2", "Row 1"), PAGE)
    assert r.statements == ()
    assert any("row 1" in x.reason and "repeat" in x.reason for x in r.rejected)
    assert "vision_repeated_rows" in {f.code for f in r.findings}


def test_the_comparison_ignores_case_and_punctuation() -> None:
    assert repeated_labels(norm(x) for x in ("Row 1", "row  1.")) == ["row 1"]


def test_distinct_row_labels_are_not_touched() -> None:
    r = check_reading(table("Row 1", "Row 2"), PAGE)
    assert len(r.statements) == 4
    assert "vision_repeated_rows" not in {f.code for f in r.findings}


def test_one_bad_table_does_not_take_a_good_one_with_it() -> None:
    bad = ReadTable(
        title="Bad", columns=COLS, rows=[ReadRow(label="Row 1", values=["Yes", "No"])] * 2
    )
    good = ReadTable(
        title="Good", columns=COLS, rows=[ReadRow(label="Row 2", values=["Yes", "No"])]
    )
    r = check_reading(PageReading(legend=LEGEND, tables=[bad, good]), PAGE)
    assert {s.row for s in r.statements} == {"Row 2"}
