"""Conditions are surfaced, not only stored (ADR 0043, owner rulings 2026-12-08). One field, one `kind`
saying where the condition came from: `note` (a footnote or a footer), `restriction` (printed inside a
class label), `partial_jurisdiction` (a guide covering part of a state). Pure; ids are fictitious."""

from core.models.appetite import Condition
from core.models.resolution import Bundle, SubjectKey
from core.resolution.authority import resolve_fact
from core.resolve import resolve_all
from tests.unit.resolution_builders import KEY, st
from tests.unit.test_resolve_all import CTX

NOTE = Condition("note", "Certain coverages vary by state")
EXCL = Condition("restriction", "Excl General Liability")
UPSTATE = Condition("partial_jurisdiction", "State-X (excludes City-Y)")
CITY = Condition("partial_jurisdiction", "City-Y")


def shown(v) -> set[tuple[str, str, tuple[str, ...]]]:
    return {(c.kind, c.text, c.statement_ids) for c in v.conditions}


def test_a_winners_conditions_are_shown() -> None:
    v = resolve_fact(KEY, [st("s1", "acceptable", conditions=(NOTE, EXCL))])
    assert shown(v) == {("note", NOTE.text, ("s1",)), ("restriction", EXCL.text, ("s1",))}


def test_agreeing_statements_conditions_are_united() -> None:
    """A hidden condition makes a wrong placement; a shown one is only a question (ruling 1)."""
    v = resolve_fact(
        KEY,
        [
            st("s1", "acceptable", conditions=(NOTE,)),
            st("s2", "acceptable", conditions=(NOTE, EXCL)),
        ],
    )
    assert shown(v) == {("note", NOTE.text, ("s1", "s2")), ("restriction", EXCL.text, ("s2",))}


def test_conditions_are_not_part_of_agreement() -> None:
    """The fact is the same with or without a condition: one answer, not a tie."""
    v = resolve_fact(KEY, [st("s1", "acceptable"), st("s2", "acceptable", conditions=(EXCL,))])
    assert v.state == "decided" and v.tied == ()


def test_a_losers_conditions_are_not_shown() -> None:
    v = resolve_fact(
        KEY, [st("new", "declined"), st("old", "acceptable", on=None, conditions=(EXCL,))]
    )
    assert v.winner.statement_id == "new" and v.conditions == ()


def test_a_partial_jurisdiction_statement_is_never_confirmed() -> None:
    v = resolve_fact(KEY, [st("up", "acceptable", conditions=(UPSTATE,))])
    assert v.winner.statement_id == "up" and v.jurisdiction_status == "not_established"


def test_its_reason_is_partial_jurisdiction() -> None:
    """The state is known; the coverage inside it is not whole. Not "the guide names no states"."""
    partial = resolve_fact(KEY, [st("up", "acceptable", conditions=(UPSTATE,))])
    nameless = resolve_fact(KEY, [st("x", "acceptable", coverage="unresolved", jurisdiction=None)])
    assert partial.jurisdiction_reason == "partial_jurisdiction"
    assert nameless.jurisdiction_reason == "guide_names_no_states"
    assert resolve_fact(KEY, [st("tx", "acceptable")]).jurisdiction_reason is None


def test_a_partial_statement_never_answers_another_state() -> None:
    other = SubjectKey("carrier-A", "US-OK", "GL", "roofing")
    v = resolve_fact(other, [st("up", "acceptable", conditions=(UPSTATE,))])
    assert v.state == "not_established" and v.winner is None


def test_a_confirmed_statement_beats_a_partial_one() -> None:
    v = resolve_fact(
        KEY, [st("up", "acceptable", conditions=(UPSTATE,)), st("whole", "declined", on=None)]
    )
    assert v.winner.statement_id == "whole" and v.jurisdiction_status == "confirmed"


def test_two_agreeing_partial_statements_are_one_answer_not_a_conflict() -> None:
    """Upstate and the city say the same: both shown, both cited, each with its own condition."""
    v = resolve_fact(
        KEY,
        [
            st("up", "acceptable", conditions=(UPSTATE,)),
            st("city", "acceptable", conditions=(CITY,)),
        ],
    )
    assert v.state == "decided" and v.tied == () and v.flags == ()
    assert v.jurisdiction_reason == "partial_jurisdiction"
    assert {c.text for c in v.conditions} == {UPSTATE.text, CITY.text}


def test_two_disagreeing_partial_statements_are_decided_on_restrictiveness_today() -> None:
    """TRIPWIRE, not an endorsement. Two guides covering different parts of one state do not
    contradict each other, yet today the more restrictive one wins: the city's decline would answer
    for upstate too. No document does this today (a class list never declines). The day one does,
    this is where to go: the sub-state model row in docs/verify.md ("A GUIDE COVERING PART OF A
    STATE")."""
    v = resolve_fact(
        KEY,
        [st("up", "acceptable", conditions=(UPSTATE,)), st("city", "declined", conditions=(CITY,))],
    )
    assert v.winner.statement_id == "city" and v.losers[0].reason == "restrictiveness"
    assert v.jurisdiction_reason == "partial_jurisdiction"


def test_a_partial_state_is_unconfirmed_in_the_matrix() -> None:
    b = Bundle(
        ("US-TX",), "request", (st("up", "acceptable", conditions=(UPSTATE,)),), (), (), (), ()
    )
    ms = resolve_all(b, ("carrier-A",), ("GL",), "roofing", CTX).by_lob["GL"]
    assert ms.matrix == {"carrier-A": {"US-TX": "writes_unconfirmed"}}
    assert ms.unconfirmed == {"carrier-A": ("US-TX",)} and ms.writes_in["carrier-A"] == ()


def test_the_api_shows_every_condition_with_its_kind_and_statements() -> None:
    from api.schemas.resolution import FactOut
    from tests.unit.test_resolution_agreeing import state

    v = resolve_fact(
        KEY,
        [st("s1", "acceptable", conditions=(NOTE,)), st("s2", "acceptable", conditions=(EXCL,))],
    )
    out = FactOut.of(state(v)).model_dump()
    assert out["conditions"] == [
        {"kind": "note", "text": NOTE.text, "statement_ids": ["s1"]},
        {"kind": "restriction", "text": EXCL.text, "statement_ids": ["s2"]},
    ]


def test_the_api_reason_is_the_verdicts_own() -> None:
    from api.schemas.resolution import FactOut
    from tests.unit.test_resolution_agreeing import state

    v = resolve_fact(KEY, [st("up", "acceptable", conditions=(UPSTATE,))])
    out = FactOut.of(state(v))
    assert (out.jurisdiction_status, out.jurisdiction_reason) == (
        "not_established",
        "partial_jurisdiction",
    )
