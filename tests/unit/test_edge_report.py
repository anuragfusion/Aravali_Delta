"""The edge report's checks (ops/edge_report.py). Names are fictitious; nothing here is appetite content."""

from collections.abc import AsyncIterator
from typing import Any

from ops.assistant import Event
from ops.edge_report import EdgeCase, Outcome, check, load_edge_cases, result, run_one


def _outcome() -> Outcome:
    status = {
        "intent": "client",
        "route": "both",
        "states": ["US-TX"],
        "carrier": None,
        "ignored": [],
    }
    return Outcome(status, {"carrier-A", "carrier-B"}, 0, ["Code line: library, not the market."])


def test_each_expectation_is_checked_and_says_what_happened() -> None:
    got = check("intent=client; route=carrier; state=US-TX; says=not the market", _outcome(), set())
    assert [(part, ok) for part, ok, _ in got] == [
        ("intent=client", True),
        ("route=carrier", False),
        ("state=US-TX", True),
        ("says=not the market", True),
    ]
    assert got[1][2] == "both"


def test_a_carrier_the_tables_hold_but_the_table_lacks_fails_by_name() -> None:
    [(_, ok, seen)] = check("all_carriers", _outcome(), {"carrier-A", "carrier-B", "carrier-C"})
    assert not ok and "carrier-C" in seen


def test_an_unknown_expectation_fails_instead_of_passing() -> None:
    [(_, ok, seen)] = check("teleports", _outcome(), set())
    assert not ok and "teleports" in seen


def test_a_known_gap_is_reported_as_one_not_as_a_failure() -> None:
    gap = EdgeCase("X", "g", "q", "", "asks", "why", "A3")
    assert result(gap, check("asks", _outcome(), set()), "") == "KNOWN GAP (A3)"
    assert result(gap, [("asks", True, "")], "") == "PASSES EARLY (A3)"
    assert result(EdgeCase("Y", "g", "q", "", "", "why", ""), [], "boom") == "FAIL"


def test_the_committed_edge_cases_use_only_known_checks() -> None:
    for case in load_edge_cases():
        for part, _ok, seen in check(case.expect, Outcome(), set()):
            assert "no check called" not in seen, (case.id, part)


def test_a_verdict_shown_without_placement_fails_the_placed_check() -> None:
    o = _outcome()
    assert check("placed", o, set())[0][1]
    o.unplaced = 2
    [(_, ok, seen)] = check("placed", o, set())
    assert not ok and seen == "2 verdicts without licence and appointment"


def test_a_cited_page_shown_without_a_link_fails_the_linked_check() -> None:
    o = _outcome()
    assert check("linked", o, set())[0][1]
    o.unlinked = 3
    [(_, ok, seen)] = check("linked", o, set())
    assert not ok and seen == "3 cited pages without a link"


async def test_a_cited_page_reaching_the_page_without_a_link_is_counted() -> None:
    """A retired verdict has no page, so no link is owed for it."""

    class Page:
        async def ask(self, q: str, earlier: tuple[str, ...]) -> AsyncIterator[Event]:
            for sid, where, link in (
                ("V1", "verdict, page 3", ""),
                ("S1", "page 2", "https://carrier.example/a.pdf#page=2"),
                ("V2", "verdict, source retired", ""),
            ):
                yield Event("source", {"sid": sid, "carrier": "Widget Mutual", "where": where,
                                       "state_note": "confirmed", "placement": "held", "link": link})  # fmt: skip

    page: Any = Page()
    o = await run_one(page, EdgeCase("T-1", "t", "q", "", "linked", "", ""))
    assert o.unlinked == 1
