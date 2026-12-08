"""A guide that names no states is a qualified answer only where "all states" reaches: states and the
district, never a territory (docs/05 "All states does not mean all 56 rows"; owner ruling 2026-12-08,
holdout Part A row 25). Two rulings met there: ADR 0033 lets such a row answer, qualified, and docs/05
keeps every reading of a sentence that never named a territory away from one. Without the second, a
roofing row with no states answered Guam. Pure; ids are fictitious."""

from core.models.resolution import Bundle, ChunkScope
from core.resolve import resolve_all
from tests.unit.resolution_builders import st
from tests.unit.test_resolve_all import CTX

REACH = frozenset({"US-TX", "US-DC"})  # a state and the district; US-GU is a territory, outside
NO_STATES = st("cna", "target", coverage="unresolved", jurisdiction=None)


def answer(juris: str, stmts=(NO_STATES,), chunks=(), reach=REACH):
    b = Bundle((juris,), "request", tuple(stmts), (), (), (), tuple(chunks), reach=reach)
    ms = resolve_all(b, ("carrier-A",), ("GL",), "roofing", CTX).by_lob["GL"]
    return ms, ms.results[0]


def test_a_guide_naming_no_states_never_answers_a_territory() -> None:
    ms, r = answer("US-GU")
    assert r.fact.state == "not_established" and r.fact.jurisdiction_status is None
    assert ms.matrix == {"carrier-A": {"US-GU": "not_established"}}
    assert ms.unconfirmed == {}


def test_a_guide_naming_no_states_still_answers_a_state_qualified() -> None:
    """The CNA case (ADR 0033) is unchanged: Texas is a state."""
    ms, r = answer("US-TX")
    assert r.fact.jurisdiction_status == "not_established"
    assert ms.matrix == {"carrier-A": {"US-TX": "writes_unconfirmed"}}


def test_the_district_is_within_reach() -> None:
    _, r = answer("US-DC")
    assert r.fact.jurisdiction_status == "not_established" and r.fact.winner is not None


def test_a_territory_with_a_no_states_chunk_is_a_cited_gap_not_an_answer() -> None:
    """The guide's chunk may still be read by a person: it is cited, never turned into a verdict."""
    chunk = ChunkScope("chunk-1", "unresolved", (), "carrier-A", ("GL",), "carrier_published")
    ms, r = answer("US-GU", chunks=[chunk])
    assert r.fact.winner is None
    assert r.gap is not None and r.gap.code == "scope_unresolved"
    assert r.gap.evidence == ("chunk-1",)


def test_a_territory_the_row_names_itself_is_answered_and_confirmed() -> None:
    """A territory enters only when the document names it; then it is a state-scoped statement."""
    ms, r = answer("US-GU", stmts=[st("gu", "target", jurisdiction="US-GU")])
    assert r.fact.jurisdiction_status == "confirmed"
    assert ms.matrix == {"carrier-A": {"US-GU": "writes"}}


def test_with_no_reach_given_no_guide_naming_no_states_answers_anywhere() -> None:
    """Fails safe: a bundle built without the reference data gives no qualified answer at all."""
    ms, r = answer("US-TX", reach=frozenset())
    assert r.fact.winner is None and ms.unconfirmed == {}
