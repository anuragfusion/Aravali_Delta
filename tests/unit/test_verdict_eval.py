"""The verdict test's scoring (ops/verdict_eval.py): a fact printed in a guide (this class, under this
line, shows this wording) against the appetite rows a branch wrote or verified. Wording is compared as
printed: a level is the person's mapping (ADR 0050, 0054), so it is never guessed here. Neutral words."""

import pytest

from ops.verdict_eval import (
    Fact,
    Row,
    class_matches,
    line_matches,
    outcome,
    pair_key,
    same_wording,
    summarise,
)

pytestmark = pytest.mark.unit


def fact(cls: str = "Class Alpha Beta", line: str | None = "Line X", wording: str = "Open") -> Fact:
    return Fact(
        "f1", "Carrier A", "a.pdf", 2, "development", cls, None, line, wording, "word", None
    )


def row(**over: object) -> Row:
    base = {"file": "a.pdf", "page": 2, "class_label": "Class Alpha Beta", "printed_label": None,
            "line": "Line X", "lob_code": None, "wording": "Open", "level": "unknown", "group": None}  # fmt: skip
    keys = {"cls": "class_label", "lob": "lob_code"}
    return Row(**(base | {keys.get(k, k): v for k, v in over.items()}))  # type: ignore[arg-type]


def test_wording_matches_whatever_the_case_spacing_or_full_stop() -> None:
    assert same_wording("Open", "  open. ")
    assert same_wording("Open to all", "OPEN  TO ALL")


def test_extra_words_match_but_a_negation_never_does() -> None:
    assert same_wording("Open", "Open class")
    assert not same_wording("Open", "Not open")
    assert not same_wording("Allowed", "Not allowed at this time")
    assert not same_wording("Open", "Closed")


def test_a_class_matches_as_printed_or_wrapped_but_one_word_never_matches_a_longer_label() -> None:
    assert class_matches("Class Alpha Beta", "class  alpha beta")
    assert class_matches(
        "Class Alpha Beta Gamma", "Class Alpha Beta"
    )  # a wrapped label's first line
    assert not class_matches("Alpha", "Alpha Beta")
    assert not class_matches("Class Alpha", "Class Gamma")


def test_a_line_matches_by_its_printed_name_its_code_or_the_codes_table() -> None:
    assert line_matches(None, row(line="Anything"))  # the fact names no line: every line
    assert line_matches("Line X", row(line="line x"))
    assert line_matches("WC", row(line=None, lob="WC"))
    assert line_matches("Workers' Comp", row(line=None, lob="WC"))  # core.enrichment.wording.LOBS
    assert line_matches("Workers' compensation", row(line=None, lob="WC"))  # LOB_NAMES
    assert not line_matches("Line X", row(line="Line Y", lob=None))
    assert not line_matches("Line X", row(line=None, lob=None))


def test_no_row_for_the_class_on_its_page_is_missing() -> None:
    assert outcome(fact(), []) == "missing"
    assert outcome(fact(), [row(cls="Class Gamma Delta")]) == "missing"
    assert outcome(fact(), [row(page=3)]) == "missing"


PAIRS = {pair_key("Open", "Closed"): "different", pair_key("Open", "Line X heading"): "not_appetite",
         pair_key("Open", "Welcome"): "same"}  # fmt: skip


def test_the_same_wording_is_correct_and_another_counts_only_as_its_pair_was_judged() -> None:
    assert outcome(fact(), [row()]) == "correct"
    assert outcome(fact(), [row(wording="Welcome")], PAIRS) == "correct"  # judged the same meaning
    assert outcome(fact(), [row(wording="Closed")], PAIRS) == "wrong"  # judged a different appetite
    assert outcome(fact(), [row(wording="Line X heading")], PAIRS) == "no_appetite_word"
    assert outcome(fact(), [row(wording="Closed")]) == "differs"  # nobody judged it: never "wrong"


def test_one_wrong_row_among_right_ones_makes_the_fact_wrong() -> None:
    assert outcome(fact(), [row(), row(wording="Closed")], PAIRS) == "wrong"


def test_a_fact_naming_no_line_against_rows_that_differ_by_line_needs_a_line() -> None:
    rows = [row(line="Line X", wording="Open"), row(line="Line Y", wording="Closed")]
    assert outcome(fact(line=None), rows, PAIRS) == "needs_line"
    assert outcome(fact(line=None), [row(line="Line X"), row(line="Line Y")]) == "correct"


def test_a_row_with_no_wording_is_unknown_never_wrong() -> None:
    assert outcome(fact(), [row(wording=None)]) == "unknown"


def test_rows_for_the_class_only_on_other_lines_are_counted_apart() -> None:
    assert outcome(fact(), [row(line="Line Y")]) == "line_unmatched"


def test_summary_counts_outcomes_and_rates_per_group() -> None:
    got = summarise([("development", "silent", "correct"), ("development", "silent", "wrong"),
                     ("development", "silent", "missing"), ("development", "silent", "unknown"),
                     ("development", "silent", "differs")])  # fmt: skip
    s = got["development/silent"]
    assert s["n"] == 5 and s["correct"] == 1 and s["wrong"] == 1 and s["differs"] == 1
    assert s["wrong_rate"] == 0.5  # wrong of answered (correct + wrong); undecided pairs are apart
    assert s["coverage"] == 0.4  # answered of all facts


def test_a_fact_with_a_group_counts_whether_its_rows_still_carry_the_group() -> None:
    from dataclasses import replace

    from ops.verdict_eval import group_kept

    f = replace(fact(), group="Group One")
    assert group_kept(f, [row(group="Guide - Group One - Class Alpha Beta")]) == "kept"
    assert group_kept(f, [row(group="Guide - Class Alpha Beta")]) == "lost"
    assert group_kept(fact(), [row()]) == "n/a"  # the fact names no group
    assert group_kept(f, []) == "n/a"  # no row for the class: nothing to carry it
