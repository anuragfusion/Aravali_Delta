"""How one turn of the test assistant uses what code asks back. The reading is faked: no model,
no database. Names are fictitious; nothing here is appetite content."""

from typing import Any
from uuid import UUID

from ops.answer_lab import Asked, Reference
from ops.assistant import _Run

PLACES = {"Texas": "US-TX", "Oklahoma": "US-OK", "Puerto Rico": "US-PR"}
REF = Reference({"Gamma": UUID(int=1)}, {}, frozenset(PLACES.values()), (), tuple(PLACES), PLACES)


class _Reads:
    """Stands in for the assistant: returns one fixed reading, routed `route`."""

    def __init__(self, asked: Asked, route: str = "both") -> None:
        self.asked, self.route = asked, route

    async def _read(self, q: str, *_: Any) -> tuple[str, Asked, str]:
        return q, self.asked, self.route


def _events(run: _Run) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    while not run.out.empty():
        e = run.out.get_nowait()
        assert e is not None
        out.setdefault(e.kind, []).append(e.data)
    return out


async def test_a_place_the_reading_lost_stops_both_columns() -> None:
    run = _Run(_Reads(Asked(None, (), (), ())), "Who writes widgets in Puerto Rico?", (), REF)  # type: ignore[arg-type]
    *_, route = await run._understand()
    assert route == "ask" and await run.route == "ask"
    assert _events(run)["ask"][0]["stops"]


async def test_a_follow_up_is_not_stopped_by_the_earlier_place() -> None:
    asked = Asked(None, ("US-OK",), (), ())
    run = _Run(_Reads(asked), "What about Oklahoma?", ("Widgets in Texas?",), REF)  # type: ignore[arg-type]
    *_, route = await run._understand()
    assert route == "both" and "ask" not in _events(run)


async def test_the_page_is_told_which_state_was_not_in_the_words() -> None:
    asked = Asked(None, ("US-TX",), (), ())
    run = _Run(_Reads(asked), "Who writes widgets in Springfield?", (), REF)  # type: ignore[arg-type]
    await run._understand()
    assert _events(run)["status"][0]["inferred"] == ("US-TX",)


async def test_a_carrier_we_do_not_hold_is_said_by_code() -> None:
    run = _Run(_Reads(Asked(None, (), (), ())), "Does Acme write widgets?", (), REF)  # type: ignore[arg-type]
    run._code_lines(Asked(None, (), (), (), unknown_carrier="Acme Widget Mutual"), [])
    said = [e["text"] for e in _events(run)["carrier"]]
    assert said == [
        "We hold no guide from Acme Widget Mutual. What follows is from the carriers we hold."
    ]
