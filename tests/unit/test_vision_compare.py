"""Two reads: agree, disagree, or one-sided. Only agreement is kept."""

import pytest

from core.chunking.vision import ReadStatement, VisionResult
from core.chunking.vision_compare import compare

pytestmark = pytest.mark.unit


def st(row: str, value: str) -> ReadStatement:
    return ReadStatement(f"T - {row} - GL: {value}.", row, "GL", value, "verbatim")


def result(*s: ReadStatement) -> VisionResult:
    return VisionResult(s, (), ())


def test_the_same_value_in_both_reads_is_agreed() -> None:
    c = compare(result(st("Roofing", "Preferred")), result(st("Roofing", "Preferred")), 1)
    assert [s.row for s in c.agreed] == ["Roofing"] and not c.disputed and not c.findings


def test_a_different_value_is_disputed_with_both_readings_and_never_agreed() -> None:
    c = compare(result(st("Roofing", "Preferred")), result(st("Roofing", "Undesirable")), 1)
    assert not c.agreed
    ((x, y),) = c.disputed
    assert (x.value, y.value) == ("Preferred", "Undesirable")
    assert [f.code for f in c.findings] == ["vision_reads_differ"]


def test_a_statement_in_one_read_only_is_single_from_either_side() -> None:
    c = compare(result(st("Roofing", "Preferred")), result(st("Siding", "Preferred")), 1)
    assert not c.agreed and {s.row for s in c.single} == {"Roofing", "Siding"}


def test_nothing_is_ever_live() -> None:
    assert compare(result(), result(), 1).needs_review


def test_a_repeated_row_label_is_matched_in_page_order_not_merged() -> None:
    one = result(st("Roofing", "Preferred"), st("Roofing", "Undesirable"))
    two = result(st("Roofing", "Preferred"), st("Roofing", "Considered"))
    c = compare(one, two, 1)
    assert [s.value for s in c.agreed] == ["Preferred"]
    ((x, y),) = c.disputed
    assert (x.value, y.value) == ("Undesirable", "Considered") and not c.single


def test_titles_are_ignored_but_a_repeat_in_one_read_only_is_single() -> None:
    a = ReadStatement(
        "Table A - Roofing - GL: Preferred.", "Roofing", "GL", "Preferred", "verbatim"
    )
    b = ReadStatement("Roofing - GL: Preferred.", "Roofing", "GL", "Preferred", "verbatim")
    c = compare(result(a, a), result(b), 1)
    assert len(c.agreed) == 1 and len(c.single) == 1
