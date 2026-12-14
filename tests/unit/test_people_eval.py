"""The test written by people (ops/people_eval.py): a console verdict with ticked results becomes a
question; the ticked text is the expected evidence, found again by its own words. Neutral words."""

import json
from pathlib import Path

import pytest

from ops.people_eval import Expected, load_people_questions, matches, split_of

pytestmark = pytest.mark.unit
SPLITS = {"development": ["Carrier A"], "validation": ["Carrier B"], "sealed": ["Carrier C"]}
TEXT = "Alpha beta gamma delta epsilon zeta eta theta iota kappa"


def row(verdict: str, ticked: list[dict[str, object]], query: str = "Alpha?") -> dict[str, object]:
    return {
        "at": "2026-12-14T00:00:00+00:00",
        "request": {"query": query, "k": 8, "filters": {"jurisdictions": ["US-TX"], "carrier_ids": []}},
        "verdict": verdict, "note": "", "answering": ticked, "shown": ticked,
    }  # fmt: skip


def tick(carrier: str = "Carrier A", text: str = TEXT) -> dict[str, object]:
    return {"list": "match", "chunk_id": "c1", "carrier": carrier, "file": "a.pdf", "page": 2,
            "path": "Heading", "text": text}  # fmt: skip


def write(tmp_path: Path, rows: list[dict[str, object]]) -> Path:
    p = tmp_path / "feedback.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p


def test_a_verdict_with_a_ticked_result_becomes_a_question(tmp_path: Path) -> None:
    qs, aside = load_people_questions(write(tmp_path, [row("right", [tick()])]), SPLITS)
    assert len(qs) == 1 and aside == []
    q = qs[0]
    assert (q.query, q.states, q.k, q.verdict, q.split) == (
        "Alpha?",
        ("US-TX",),
        8,
        "right",
        "development",
    )
    assert q.expected == (Expected("Carrier A", "a.pdf", 2, TEXT),)


def test_a_verdict_with_nothing_ticked_is_set_aside_not_scored(tmp_path: Path) -> None:
    qs, aside = load_people_questions(write(tmp_path, [row("wrong", [])]), SPLITS)
    assert qs == [] and len(aside) == 1


def test_the_same_question_asked_twice_keeps_the_latest_verdict(tmp_path: Path) -> None:
    first, later = row("wrong", [tick()]), row("right", [tick()])
    later["at"] = "2026-12-14T01:00:00+00:00"
    qs, _ = load_people_questions(write(tmp_path, [first, later]), SPLITS)
    assert [q.verdict for q in qs] == ["right"]


def test_the_split_follows_the_carrier_of_the_expected_evidence() -> None:
    assert split_of("Carrier B", SPLITS) == "validation"
    assert split_of("Carrier C", SPLITS) == "sealed"
    assert split_of("Carrier Z", SPLITS) == "unassigned"
    assert split_of(None, SPLITS) == "unassigned"


@pytest.mark.parametrize(
    ("hit", "found"),
    [
        (TEXT, True),
        (
            "Heading › " + TEXT.upper() + " and more words after it",
            True,
        ),  # case and context ignored
        (
            "alpha beta gamma delta epsilon zeta eta theta",
            True,
        ),  # 8 of 10 words: a re-chunk boundary
        ("alpha beta gamma", False),
        ("kappa iota theta eta zeta", False),
    ],
)
def test_expected_evidence_is_found_by_its_own_words(hit: str, found: bool) -> None:
    assert matches(Expected("Carrier A", "a.pdf", 2, TEXT), hit) is found
