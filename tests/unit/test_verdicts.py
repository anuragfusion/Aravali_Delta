"""Verdict sources built by code from core's resolver results (ops/verdicts.py). The resolver's results
are stand-ins with fictitious ids; nothing here is appetite content."""

from types import SimpleNamespace as NS
from typing import Any
from uuid import UUID

from ops.answer_check import UNCONFIRMED
from ops.verdicts import RETIRED, verdict_sources

NAMES = {"carrier-A": "Widget Mutual"}
LINES = {"GL": "General liability"}
PAGE_12 = NS(page_start=12)


def _result(state: str = "US-TX", confirmed: bool = True, value: str = "target") -> Any:
    winner = NS(statement_id="st-1", value=value)
    fact = NS(winner=winner, conditions=(), jurisdiction_status="confirmed" if confirmed else None)
    return NS(carrier_id="carrier-A", jurisdiction=state, fact=fact)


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
