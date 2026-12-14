"""Model review of verdict facts and the row audit (ops/review_verdicts.py). A truth fact is kept only when
every reviewer keeps it (ops/review_questions.combine); an audited row is confirmed only when every
reviewer confirms it, wrong only when every reviewer rejects it, else disputed. Neutral words."""

import pytest

from ops.review_verdicts import ask_text, audit_sample, audit_verdict

pytestmark = pytest.mark.unit


def item(cls: str, line: str | None = "Line X") -> dict[str, object]:
    return {"class_label": cls, "group": None, "line": line, "wording": "Open", "states": None}


def test_the_reviewer_sees_every_field_numbered_and_the_texts_marked_as_data() -> None:
    got = ask_text([item("Class Alpha"), item("Class Beta", None)], "page words", "other words")
    assert "1. class: Class Alpha | group: - | line: Line X | wording: Open | states: -" in got
    assert "2. class: Class Beta | group: - | line: (every line) | wording: Open" in got
    assert "<<<PAGE TEXT\npage words\nPAGE TEXT>>>" in got and "other words" in got


def test_the_audit_sample_is_fixed_by_its_seed_and_never_larger_than_asked() -> None:
    rows = [{"file": "a.pdf", "page": n, "class_label": f"Class {n}"} for n in range(50)]
    a = audit_sample(rows, 10, "seed")
    assert (
        len(a) == 10
        and a == audit_sample(rows, 10, "seed")
        and a != audit_sample(rows, 10, "other")
    )
    assert audit_sample(rows[:3], 10, "seed") == rows[:3]


def test_an_audited_row_is_confirmed_or_wrong_only_when_every_reviewer_agrees() -> None:
    assert audit_verdict({"m1": "keep", "m2": "keep"}) == "confirmed"
    assert audit_verdict({"m1": "reject", "m2": "reject"}) == "wrong"
    assert audit_verdict({"m1": "keep", "m2": "reject"}) == "disputed"
    assert audit_verdict({"m1": "keep", "m2": "failed"}) == "disputed"
