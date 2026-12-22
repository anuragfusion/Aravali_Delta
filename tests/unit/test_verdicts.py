"""Verdict sources built by code from core's resolver results (ops/verdicts.py). The resolver's results
are stand-ins with fictitious ids; nothing here is appetite content."""

from types import SimpleNamespace as NS
from typing import Any
from uuid import UUID

from ops.answer_check import UNCONFIRMED
from ops.verdicts import RETIRED, placement_words, verdict_sources

NAMES = {"carrier-A": "Widget Mutual"}
LINES = {"GL": "General liability"}
PAGE_12 = NS(page_start=12)
HELD = NS(licence="held", appointment="not_recorded", loa="not_recorded", appointment_type=None)


def _result(
    state: str = "US-TX", confirmed: bool = True, value: str = "target", placement: Any = HELD
) -> Any:
    winner = NS(statement_id="st-1", value=value)
    fact = NS(winner=winner, conditions=(), jurisdiction_status="confirmed" if confirmed else None)
    return NS(carrier_id="carrier-A", jurisdiction=state, fact=fact, placement=placement)


def _resolved(results: list[Any], hit: Any) -> Any:
    evidence = {"st-1": NS(chunk_id=UUID(int=9), hit=hit)}
    return NS(resolution=NS(by_lob={"GL": NS(results=tuple(results))}), evidence=evidence)


def _sources(results: list[Any], hit: Any = PAGE_12) -> list[Any]:
    req = NS(class_label="Widgets")
    return verdict_sources([req], [_resolved(results, hit)], NAMES, LINES, None)  # type: ignore[list-item]


def test_a_verdict_cites_its_page() -> None:
    [s] = _sources([_result()])
    assert (s.carrier, s.where) == ("Widget Mutual", "verdict, page 12")
    assert s.text == "General liability (GL), business class Widgets: target."


def test_a_verdict_whose_chunk_was_retired_keeps_its_verdict_marked_retired() -> None:
    """ADR 0030 ruling 5: true when decided, so kept; the mark is visible and no page is given."""
    [s] = _sources([_result()], hit=None)
    assert s.where == f"verdict, {RETIRED}" and "page" not in s.where
    assert s.text.endswith(": target.")


def test_the_same_verdict_in_two_states_is_one_source() -> None:
    [s] = _sources([_result("US-TX"), _result("US-OK")])
    assert s.state_note.endswith("US-TX, US-OK")


def test_a_guide_naming_no_state_says_nothing_about_a_province() -> None:
    assert _sources([_result("CA-ON", confirmed=False)]) == []
    [s] = _sources([_result("US-TX", confirmed=False)])
    assert s.state_note.startswith(UNCONFIRMED)


def test_every_verdict_carries_its_placement() -> None:
    """Invariant 13: appetite is not placement, so each verdict says what the agency holds there."""
    [s] = _sources([_result()])
    assert s.placement == "licence held · appointment not recorded · line of authority not recorded"


def test_not_recorded_is_never_said_as_not_held() -> None:
    """A missing record is not "not held" (core/models/resolution.py Placement)."""
    none = NS(
        licence="not_recorded",
        appointment="not_recorded",
        loa="not_recorded",
        appointment_type=None,
    )
    assert "not held" not in placement_words(none)
    lapsed = NS(licence="not_held", appointment="lapsed", loa="held", appointment_type=None)
    assert (
        placement_words(lapsed) == "licence not held · appointment lapsed · line of authority held"
    )


def test_a_held_appointment_says_its_kind() -> None:
    held = NS(licence="held", appointment="held", loa="held", appointment_type="wholesaler")
    assert "appointment held (wholesaler)" in placement_words(held)


def test_two_states_with_different_placement_stay_apart() -> None:
    """The same verdict in TX and OK is one source only when the agency holds the same in both."""
    unlicensed = NS(
        licence="not_held", appointment="not_recorded", loa="not_recorded", appointment_type=None
    )
    out = _sources([_result("US-TX"), _result("US-OK", placement=unlicensed)])
    assert [s.state_note[-5:] for s in out] == ["US-TX", "US-OK"]
