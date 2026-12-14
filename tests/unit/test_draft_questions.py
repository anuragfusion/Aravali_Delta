"""Drafted test questions (ops/draft_questions.py): which pages are drafted from, how a drafted quote is
checked against the document's own text, and how a person's keep / reject / edit becomes the test.
Neutral words; no appetite content."""

import pytest

from ops.draft_questions import (
    Candidate,
    DraftQuestion,
    PageRef,
    approved,
    candidates_for,
    pick_pages,
)

pytestmark = pytest.mark.unit
REF = PageRef("Carrier A", "a.pdf", 2, "sealed")
PAGE_TEXT = "Alpha beta gamma delta.\nEpsilon zeta eta theta iota kappa."


def draft(quote: str, question: str = "Does Carrier A take alpha?") -> DraftQuestion:
    return DraftQuestion(question=question, quote=quote, kind="fact", state=None)


def test_page_one_is_always_drafted_and_the_rest_are_fixed_by_the_seed() -> None:
    pages = list(range(1, 21))
    a = pick_pages(pages, 4, "doc.pdf")
    assert a[0] == 1 and len(a) == 4 and a == sorted(a)
    assert pick_pages(pages, 4, "doc.pdf") == a
    assert pick_pages([3, 5], 4, "doc.pdf") == [3, 5]


def test_a_quote_found_whole_on_the_page_makes_a_text_question() -> None:
    (c,) = candidates_for(REF, [draft("Epsilon zeta eta theta")], PAGE_TEXT)
    assert (c.quote_status, c.visual, c.split, c.page) == ("intact", False, "sealed", 2)


def test_a_quote_not_on_the_page_is_kept_apart_as_visual() -> None:
    (c,) = candidates_for(REF, [draft("Omega psi chi")], PAGE_TEXT)
    assert c.quote_status == "missing" and c.visual


def test_candidate_ids_are_stable_and_distinct() -> None:
    one = candidates_for(REF, [draft("Alpha beta"), draft("Gamma delta")], PAGE_TEXT)
    two = candidates_for(REF, [draft("Alpha beta"), draft("Gamma delta")], PAGE_TEXT)
    assert [c.id for c in one] == [c.id for c in two] and len({c.id for c in one}) == 2


def cand(cid: str, visual: bool = False) -> Candidate:
    return Candidate(cid, "Carrier A", "a.pdf", 2, "validation", "Q?", "Alpha beta", "fact", None,
                     "garbled" if visual else "intact", visual)  # fmt: skip


def test_only_kept_or_edited_candidates_become_questions_and_the_latest_decision_wins() -> None:
    cands = [cand("c1"), cand("c2"), cand("c3")]
    decisions = [
        {"id": "c1", "decision": "keep", "at": "1"},
        {"id": "c2", "decision": "keep", "at": "1"},
        {"id": "c2", "decision": "reject", "at": "2"},
        {"id": "c3", "decision": "edit", "question": "Better question?", "at": "1"},
    ]
    got = {q["id"]: q for q in approved(cands, decisions)}
    assert set(got) == {"c1", "c3"}
    assert got["c3"]["question"] == "Better question?" and got["c1"]["question"] == "Q?"
    assert got["c1"]["split"] == "validation" and got["c1"]["quote"] == "Alpha beta"
    assert set(got["c1"]) == {
        "id",
        "carrier",
        "file",
        "page",
        "area",
        "visual",
        "split",
        "question",
        "quote",
    }


def test_a_candidate_nobody_decided_on_is_not_a_question() -> None:
    assert approved([cand("c1")], []) == []


def test_pages_already_drafted_are_known_per_file_and_never_drafted_again() -> None:
    from ops.draft_questions import drafted_pages, file_key_of

    rows = [
        {"file": "a.pdf", "page": 1},
        {"file": "a.pdf", "page": 4},
        {"file": "b.pdf", "page": 2},
    ]
    done = drafted_pages(rows)
    assert done == {"a.pdf": {1, 4}, "b.pdf": {2}}
    remaining = [p for p in range(1, 7) if p not in done["a.pdf"]]
    assert (
        pick_pages(remaining, 2, "a.pdf")[0] == 2
    )  # page 1 was drafted: the next first page leads
    assert file_key_of("Day%202.pdf") == file_key_of("Day_202.PDF")
