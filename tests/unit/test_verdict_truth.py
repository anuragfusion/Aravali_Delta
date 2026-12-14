"""Truth facts for the verdict test (ops/verdict_truth.py): which pages are read, how code checks a drafted
fact against the guide's own text before any model reviews it, and how kept facts become the test.
Neutral words; no appetite content."""

import pytest

from ops.verdict_truth import (
    DraftFact,
    PageRef,
    approved,
    check,
    facts_for,
    wanted_pages,
)

pytestmark = pytest.mark.unit
REF = PageRef("Carrier A", "a.pdf", 2, "development")
PAGE = "Group One\nClass Alpha Beta | Line X | dot\nClass Gamma | Line Y | ring"
DOC = PAGE + "\nKey: dot = Open; ring = Closed"


def draft(**over: object) -> DraftFact:
    base = {"class_label": "Class Alpha Beta", "group": "Group One", "line": "Line X",
            "wording": "Open", "shown_by": "mark", "states": None}  # fmt: skip
    return DraftFact.model_validate(base | over)


def test_a_silent_guide_is_read_whole_and_a_rule_guide_only_where_its_rows_are() -> None:
    assert wanted_pages([1, 2, 3], set()) == [1, 2, 3]
    assert wanted_pages([1, 2, 3], {2, 9}) == [2]


def test_a_fact_printed_on_the_page_passes_the_code_check() -> None:
    assert check(draft(), PAGE, DOC) is None


def test_the_class_group_and_line_must_be_on_the_page_and_the_wording_in_the_guide() -> None:
    assert check(draft(class_label="Class Omega"), PAGE, DOC) == "class not in the page text"
    assert check(draft(group="Group Nine"), PAGE, DOC) == "group not in the page text"
    assert check(draft(line="Line Z"), PAGE, DOC) == "line not in the guide text"
    assert check(draft(wording="Shut"), PAGE, DOC) == "wording not in the guide text"


def test_a_line_or_group_left_empty_is_not_checked() -> None:
    assert check(draft(line=None, group=None), PAGE, DOC) is None


def test_facts_carry_their_page_split_and_a_stable_id_and_failures_keep_their_reason() -> None:
    a = facts_for(REF, [draft(), draft(class_label="Class Omega")], PAGE, DOC)
    b = facts_for(REF, [draft()], PAGE, DOC)
    assert a[0].id == b[0].id and a[0].id != a[1].id
    assert (a[0].split, a[0].page, a[0].check) == ("development", 2, "ok")
    assert a[1].check == "class not in the page text"


def test_only_facts_that_passed_the_code_check_and_were_kept_become_the_test() -> None:
    ok, bad = facts_for(REF, [draft(), draft(class_label="Class Omega")], PAGE, DOC)
    decisions = [{"id": ok.id, "decision": "reject", "at": "1"}, {"id": ok.id, "decision": "keep", "at": "2"},
                 {"id": bad.id, "decision": "keep", "at": "2"}]  # fmt: skip
    got = approved([ok, bad], decisions)
    assert [r["id"] for r in got] == [
        ok.id
    ]  # the latest decision wins; a failed check never counts
    assert got[0]["wording"] == "Open" and got[0]["group"] == "Group One"
