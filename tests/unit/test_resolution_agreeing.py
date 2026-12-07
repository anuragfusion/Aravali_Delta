"""Statements that say the same thing are one answer, not a tie (owner ruling 2026-12-07). The same fact
in two documents is normal (a state guide and the national guide); `unresolved` means the statements
say DIFFERENT things and nothing picks between them, never "there are several". Every agreeing
statement stays cited. Fictitious ids only."""

from dataclasses import replace
from datetime import date

from api.schemas.resolution import FactOut
from core.models.resolution import CarrierState, FactVerdict, MultiState
from core.models.resolve import Resolution
from core.resolution.authority import resolve_fact
from core.resolution.jurisdiction import decide_within_level
from core.retrieve_all import _cited
from tests.unit.resolution_builders import KEY, st

L2 = "carrier_to_agency"


def three(**kw: object) -> list:  # type: ignore[type-arg]
    return [st(sid, "target", **kw) for sid in ("s3", "s1", "s2")]  # type: ignore[arg-type]


def test_three_identical_statements_are_one_verdict_not_a_tie() -> None:
    r = decide_within_level(three())
    assert r.winner is not None and r.tied == ()
    assert {r.winner.statement_id, *(s.statement_id for s in r.agreeing)} == {"s1", "s2", "s3"}


def test_the_answer_is_the_same_whatever_order_the_statements_arrive_in() -> None:
    a, b = decide_within_level(three()), decide_within_level(list(reversed(three())))
    assert a.winner == b.winner and a.winner is not None and a.winner.statement_id == "s1"


def test_agreeing_statements_decide_the_fact_and_all_of_them_are_its_basis() -> None:
    v = resolve_fact(KEY, three(level=L2))
    assert (v.state, v.tied) == ("decided", ())
    out = FactOut.of(state(v))
    assert out.verdict != "unresolved" and sorted(out.basis) == ["s1", "s2", "s3"]
    assert "unresolved" not in out.reason


def test_every_agreeing_statement_is_cited() -> None:
    stmts = [
        replace(st(sid, "target"), source_chunk_id=f"chunk-{sid}") for sid in ("s1", "s2", "s3")
    ]
    v = resolve_fact(KEY, stmts)
    assert set(citations_of(v).values()) == {"chunk-s1", "chunk-s2", "chunk-s3"}


def state(v: FactVerdict) -> CarrierState:
    return CarrierState("carrier-A", "US-TX", v, None, None, None, None)  # type: ignore[arg-type]


def citations_of(v: FactVerdict) -> dict[str, str]:
    m = MultiState((state(v),), {}, {}, {}, ("US-TX",), (), (), (), (), (), "request")
    return _cited(Resolution({"GL": m}))


def test_the_same_value_with_different_exclusions_is_not_agreement() -> None:
    r = decide_within_level([st("a", "target"), st("b", "target", excluded=("US-CA",))])
    assert r.winner is None and {s.statement_id for s in r.tied} == {"a", "b"}


def test_the_same_value_for_two_different_programs_is_not_agreement() -> None:
    r = decide_within_level(
        [st("a", "target", program="prog-1"), st("b", "target", program="prog-2")]
    )
    assert r.winner is None


def test_different_values_left_tied_stay_unresolved() -> None:
    nat = st("nat", "target", coverage="national", jurisdiction=None, on=date(2026, 6, 1))
    r = decide_within_level([nat, st("state", "declined")])
    assert r.winner is None and r.agreeing == ()


def test_a_beaten_statement_is_still_a_loser_not_an_agreeing_one() -> None:
    r = decide_within_level([st("old", "target", on=date(2025, 1, 1)), *three()])
    assert "old" in [x.statement.statement_id for x in r.losers]
    assert "old" not in [s.statement_id for s in r.agreeing]
