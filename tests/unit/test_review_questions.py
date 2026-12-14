"""Model review of drafted questions (ops/review_questions.py): a candidate is kept only when every
reviewer keeps it, a reviewer that says nothing about it rejects it, and decisions already made (by a
person or an earlier review) are left alone. Neutral words."""

import pytest

from ops.review_questions import ReviewItem, combine, open_by_page, verdicts

pytestmark = pytest.mark.unit


def cand(cid: str, file: str = "a.pdf", page: int = 1) -> dict[str, object]:
    return {
        "id": cid,
        "file": file,
        "page": page,
        "question": "Q?",
        "quote": "Alpha",
        "kind": "fact",
    }


def test_open_candidates_are_grouped_by_page_and_decided_ones_left_alone() -> None:
    cands = [cand("c1"), cand("c2"), cand("c3", page=2)]
    pages = open_by_page(cands, decided={"c2"})
    assert pages == {("a.pdf", 1): [cands[0]], ("a.pdf", 2): [cands[2]]}


def test_a_reviewer_reply_maps_back_by_number_and_silence_is_a_rejection() -> None:
    group = [cand("c1"), cand("c2"), cand("c3")]
    items = [ReviewItem(n=1, decision="keep", reason="fine"), ReviewItem(n=3, decision="reject", reason="vague"),
             ReviewItem(n=9, decision="keep", reason="no such question")]  # fmt: skip
    got = verdicts(group, items)
    assert got == {
        "c1": ("keep", "fine"),
        "c2": ("reject", "no verdict"),
        "c3": ("reject", "vague"),
    }


def test_a_question_is_kept_only_when_every_reviewer_keeps_it() -> None:
    a = {"c1": ("keep", "ok"), "c2": ("keep", "ok"), "c3": ("reject", "bad")}
    b = {"c1": ("keep", "fine"), "c2": ("reject", "quote does not answer"), "c3": ("keep", "ok")}
    got = combine({"kimi": a, "qwen": b})
    assert got["c1"][0] == "keep" and got["c2"][0] == "reject" and got["c3"][0] == "reject"
    assert "qwen: quote does not answer" in got["c2"][1]


def test_only_failed_reviews_are_open_again_and_a_person_s_decision_never_is() -> None:
    from ops.review_questions import settled

    rows = [
        {"id": "c1", "decision": "reject", "at": "1", "reason": "kimi: review failed; qwen: ok"},
        {"id": "c2", "decision": "reject", "at": "1", "reason": "kimi: vague; qwen: vague"},
        {"id": "c3", "decision": "reject", "at": "1", "reason": "kimi: review failed"},
        {"id": "c3", "decision": "keep", "at": "2"},  # a person, later: settled
    ]
    assert settled(rows, retry_failed=True) == {"c2", "c3"}
    assert settled(rows, retry_failed=False) == {"c1", "c2", "c3"}
