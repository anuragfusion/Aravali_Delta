"""ops.switch_preview.compare: pattern rows against reader rows for one document, and the gate.

Fictitious classes and levels only ("class-1"); no carrier content.
"""

import pytest

from ops.switch_preview import compare

pytestmark = pytest.mark.unit


def r(cls: str, lob: str = "GL", level: str = "target") -> tuple[str, str, str]:
    return (cls, lob, level)


def test_the_same_rows_pass_with_no_difference() -> None:
    rows = [r("class-1"), r("class-2", "WC", "declined")]
    p = compare(rows, list(rows))
    assert (p.pattern_rows, p.reader_rows) == (2, 2)
    assert p.passes and not p.pattern_only and not p.reader_only and not p.level_differs
    assert not p.halts and p.by_lob == {"GL": (1, 1), "WC": (1, 1)}


def test_a_class_only_the_pattern_had_fails_the_gate_even_with_more_rows() -> None:
    p = compare([r("class-1"), r("class-2")], [r("class-1"), r("class-3"), r("class-4")])
    assert p.pattern_only == [("class-2", "GL")] and len(p.reader_only) == 2
    assert not p.passes and "1 class" in p.reason


def test_fewer_rows_fail_the_gate_even_with_no_class_lost() -> None:
    p = compare([r("class-1"), r("class-1", level="declined")], [r("class-1")])
    assert not p.pattern_only and not p.passes and "fewer rows" in p.reason


def test_a_class_is_matched_by_its_wording_ignoring_case_spacing_and_punctuation() -> None:
    p = compare([r("Class  One, Inc.")], [r("class one inc")])
    assert p.passes and not p.pattern_only and not p.reader_only


def test_a_level_difference_on_the_same_class_and_line_is_listed() -> None:
    p = compare([r("class-1", level="target")], [r("class-1", level="acceptable")])
    assert p.level_differs == [("class-1", "GL", ("target",), ("acceptable",))]
    assert not p.passes and "level" in p.reason


def test_no_reader_row_on_a_document_with_pattern_rows_is_a_halt() -> None:
    p = compare([r("class-1")], [])
    assert p.halts and not p.passes
