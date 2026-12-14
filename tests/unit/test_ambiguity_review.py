"""Ambiguity review (ops/ambiguity_review.py): a kept question that does not say which of its carrier's
guides it is about is unfair to the search test. Only carriers with several guides are checked, only
kept questions, and only a rejection is written (a keep changes nothing). Neutral words."""

import pytest

from ops.ambiguity_review import groups_to_check, rejections
from ops.review_questions import ReviewItem

pytestmark = pytest.mark.unit


def cand(cid: str, carrier: str, file: str) -> dict[str, object]:
    return {"id": cid, "carrier": carrier, "file": file, "page": 1, "question": "Q?", "quote": "Alpha",
            "kind": "fact", "split": "development"}  # fmt: skip


def test_only_kept_questions_of_carriers_with_several_guides_are_checked_grouped_by_guide() -> None:
    cands = [cand("c1", "Many", "a.pdf"), cand("c2", "Many", "a.pdf"), cand("c3", "Many", "b.pdf"),
             cand("c4", "One", "z.pdf"), cand("c5", "Many", "b.pdf")]  # fmt: skip
    kept = {"c1", "c2", "c3", "c4"}  # c5 was rejected before
    got = groups_to_check(cands, kept, guides={"Many": 5, "One": 1}, min_guides=3)
    assert {k: [c["id"] for c in v] for k, v in got.items()} == {
        ("Many", "a.pdf"): ["c1", "c2"], ("Many", "b.pdf"): ["c3"],
    }  # fmt: skip


def test_only_rejections_become_decisions_and_they_name_the_check() -> None:
    group = [cand("c1", "Many", "a.pdf"), cand("c2", "Many", "a.pdf")]
    items = [ReviewItem(n=1, decision="keep", reason="names the class"),
             ReviewItem(n=2, decision="reject", reason="any guide answers it")]  # fmt: skip
    rows = rejections(group, items, reviewer="m1", at="2026-12-14T00:00:00+00:00")
    assert rows == [{"id": "c2", "decision": "reject", "at": "2026-12-14T00:00:00+00:00",
                     "reviewer": "model:m1:ambiguity",
                     "reason": "ambiguous across the carrier's guides: any guide answers it"}]  # fmt: skip


def test_a_question_the_reviewer_says_nothing_about_is_left_as_it_was() -> None:
    group = [cand("c1", "Many", "a.pdf")]
    assert rejections(group, [], reviewer="m1", at="t") == []  # silence is not a rejection here
