"""The multi-state test's pure parts (ops/state_eval.py): which searches a question gets, how a returned
chunk is judged against what its document itself declares, and the summary. Neutral words; no appetite
content."""

from collections.abc import Sequence
from typing import Any

import pytest

from ops.retrieval_eval import EvalQuestion
from ops.state_eval import (
    DocScope,
    Search,
    StateOutcome,
    Truth,
    doc_scope,
    file_key,
    judge_hit,
    names_state,
    plan_searches,
    summarise,
)

pytestmark = pytest.mark.unit
UNIVERSE = ("US-AZ", "US-CA", "US-IN", "US-NY", "US-TX", "US-VA", "US-WV")
NAMES = {"arizona": "US-AZ", "california": "US-CA", "indiana": "US-IN", "new york": "US-NY",
         "texas": "US-TX", "virginia": "US-VA", "west virginia": "US-WV"}  # fmt: skip


def scope(
    sid: str, include: Sequence[str] = (), exclude: Sequence[str] = (), judgment: bool = False
) -> DocScope:
    return DocScope(sid, f"{sid}.pdf", frozenset(include), frozenset(exclude), judgment)


def truth(*docs: DocScope, own: dict[str, frozenset[str]] | None = None) -> Truth:
    return Truth({d.source_id: d for d in docs}, own or {}, UNIVERSE, NAMES)


def question(qid: str, file: str) -> EvalQuestion:
    return EvalQuestion(qid, "Carrier A", file, 1, "area", False, "dev", "Alpha?", "Alpha beta")


def plan(t: Truth, *qs: EvalQuestion, seed: int = 1, per: int = 3) -> list[Search]:
    return plan_searches(list(qs), t, seed, per)


def test_a_row_naming_all_states_means_the_universe_less_its_exclusions() -> None:
    row: dict[str, Any] = {"source_id": "s1", "file": "a.pdf", "include": ["US-*"], "exclude": ["US-TX"],
                           "judgment": True}  # fmt: skip
    d = doc_scope(row, {"US": UNIVERSE})
    assert d.include == frozenset(UNIVERSE) and d.exclude == {"US-TX"} and d.judgment


def test_file_names_match_across_percent_encoding_and_case() -> None:
    assert file_key("Day%202%20-%20Final.PDF") == file_key("Day_202_20-_20Final.pdf")


def test_a_guide_naming_no_states_is_asked_for_unstated_states_and_its_exclusions() -> None:
    t = truth(scope("s1", exclude=["US-NY"]))
    searches = plan(t, question("q1", "s1.pdf"))
    unstated = [s.state for s in searches if s.expect == "unstated"]
    assert len(unstated) == 4 and "US-NY" not in unstated
    assert [(s.state, s.expect) for s in searches if s.expect == "absent"] == [("US-NY", "absent")]


def test_a_guide_naming_states_is_asked_inside_and_outside_them() -> None:
    t = truth(scope("s1", include=["US-AZ", "US-CA"]))
    searches = plan(t, question("q1", "s1.pdf"))
    assert {s.state for s in searches if s.expect == "match"} == {"US-AZ", "US-CA"}
    outside = [s.state for s in searches if s.expect == "absent"]
    assert len(outside) == 3 and not set(outside) & {"US-AZ", "US-CA"}


def test_a_guide_naming_every_state_has_nothing_outside() -> None:
    searches = plan(truth(scope("s1", include=UNIVERSE)), question("q1", "s1.pdf"))
    assert len(searches) == 3 and {s.expect for s in searches} == {"match"}


def test_a_quote_naming_its_own_states_is_asked_for_those_only() -> None:
    t = truth(scope("s1"), own={"q1": frozenset({"US-TX", "US-VA"})})
    searches = plan(t, question("q1", "s1.pdf"))
    assert sorted((s.state, s.expect) for s in searches) == [("US-TX", "match"), ("US-VA", "match")]


def test_the_plan_is_fixed_by_the_seed_and_one_question_never_moves_another() -> None:
    t = truth(scope("s1"), scope("s2"))
    alone = plan(t, question("q2", "s2.pdf"))
    together = plan(t, question("q1", "s1.pdf"), question("q2", "s2.pdf"))
    assert [s for s in together if s.question_id == "q2"] == alone
    assert plan(t, question("q2", "s2.pdf")) == alone


def test_a_question_whose_guide_has_no_ground_truth_is_refused() -> None:
    with pytest.raises(KeyError):
        plan(truth(scope("s1")), question("q1", "other.pdf"))


@pytest.mark.parametrize(
    ("text", "state", "named"),
    [
        ("Rows for Texas only", "US-TX", True),
        ("Rows for West Virginia only", "US-VA", False),  # the longer name is taken first
        ("Rows for West Virginia and Virginia", "US-VA", True),
        ("IN APPETITE: alpha", "US-IN", False),  # an ambiguous code alone is a word
        ("Alpha (CA, IN, TX only)", "US-IN", True),  # ... and a state in a list of codes
        ("Alpha TX beta", "US-TX", True),
        ("Alpha beta", "US-TX", False),
    ],
)
def test_names_state(text: str, state: str, named: bool) -> None:
    assert names_state(text, state, NAMES) is named


def test_a_returned_chunk_is_judged_by_what_its_own_guide_declares() -> None:
    t = truth(scope("in", include=["US-TX"]), scope("none"), scope("ex", exclude=["US-NY"]))
    assert judge_hit("in", "Alpha", "US-TX", t) == "ok"
    assert judge_hit("in", "Alpha", "US-CA", t) == "leak_outside"
    assert judge_hit("none", "Alpha", "US-CA", t) == "leak_unstated"
    assert judge_hit("none", "Alpha for California", "US-CA", t) == "names_state"
    assert judge_hit("ex", "Alpha", "US-NY", t) == "leak_excluded"
    assert judge_hit("missing", "Alpha", "US-NY", t) == "unknown_doc"


def outcome(expect: str, match: int | None, apart: int | None, verdicts: Sequence[str] = (),
            judgment: bool = False) -> StateOutcome:  # fmt: skip
    return StateOutcome("q1", "dev", "US-TX", expect, judgment, match, apart, tuple(verdicts))


def test_summary_counts_each_expectation_and_the_leaks() -> None:
    rows = [
        outcome("match", 1, None, ["ok", "leak_unstated"]),
        outcome("match", None, 2, ["names_state"]),
        outcome("unstated", None, 3),
        outcome("unstated", 2, None, ["leak_unstated"]),
        outcome("absent", 4, None, ["leak_outside"], judgment=True),
    ]
    m = summarise(rows, at=5)["dev"]
    assert (m["match_n"], m["match_recall"], m["match_only_unstated"]) == (2, 0.5, 0.5)
    assert (m["unstated_n"], m["unstated_recall"], m["unstated_given_state"]) == (2, 0.5, 0.5)
    assert (m["absent_n"], m["absent_answer_returned"]) == (1, 1.0)
    assert (m["searches"], m["searches_with_leak"]) == (5, 0.6)
    assert (m["hits"], m["hits_leaked"], m["hits_names_state"]) == (5, 0.6, 0.2)
    assert summarise(rows, at=5)["dev/firm"]["searches"] == 4  # judgment calls left out


def test_summary_reads_only_the_top_ranks() -> None:
    m = summarise([outcome("match", 6, None, ["ok"] * 5 + ["leak_unstated"])], at=5)["dev"]
    assert (m["match_recall"], m["searches_with_leak"], m["hits"]) == (0.0, 0.0, 5)
