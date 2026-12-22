"""What the test assistant asks back (ops/clarify.py). Names are fictitious; nothing here is appetite content."""

from uuid import UUID

from ops.answer_lab import Asked, Reference
from ops.clarify import inferred_states, places_named, what_to_ask

A, B, C = UUID(int=1), UUID(int=2), UUID(int=3)
PLACES = {"Texas": "US-TX", "Oklahoma": "US-OK", "Puerto Rico": "US-PR", "Ontario": "CA-ON"}
NAMES = {"Texas Widget Mutual": A, "Beta North America": B, "Gamma": C}
NARROW = [(A, "Widget Repair"), (B, "Widget Repair Shops")]
BROAD = [(owner, f"Widgets {owner.int}{k}") for owner in (A, B, C) for k in "ABCDEFGH"]  # 24 > 20


def _ref(labels: list[tuple[UUID, str]] = NARROW) -> Reference:
    return Reference(NAMES, {}, frozenset(PLACES.values()), tuple(labels), tuple(PLACES), PLACES)


def _asked(states: tuple[str, ...] = (), phrases: tuple[str, ...] = ()) -> Asked:
    return Asked(None, states, (), (), phrases=phrases)


def test_a_place_named_but_not_read_stops_the_answer() -> None:
    ask = what_to_ask(_asked(), "Who writes widgets in Puerto Rico?", _ref())
    assert ask is not None and ask.stops
    assert ask.options == ("Same question for Puerto Rico",)


def test_a_place_that_was_read_asks_nothing() -> None:
    assert what_to_ask(_asked(("US-PR",)), "Who writes widgets in Puerto Rico?", _ref()) is None


def test_a_carrier_named_after_a_state_is_not_a_place() -> None:
    said = "Does Texas Widget Mutual write widgets in Oklahoma?"
    assert places_named(said, PLACES, NAMES) == {"Oklahoma": "US-OK"}
    assert what_to_ask(_asked(("US-OK",)), said, _ref()) is None


def test_a_two_letter_code_counts_only_in_capitals() -> None:
    assert places_named("widgets in OK", PLACES, NAMES) == {"Oklahoma": "US-OK"}
    assert places_named("is it ok to write widgets", PLACES, NAMES) == {}


def test_a_state_read_but_not_named_is_reported_as_inferred() -> None:
    assert inferred_states(("US-TX",), "Who writes widgets in Springfield?", PLACES, NAMES) == (
        "US-TX",
    )
    assert inferred_states(("US-TX",), "Who writes widgets in Texas?", PLACES, NAMES) == ()


def test_an_earlier_question_names_the_state_for_a_follow_up() -> None:
    said = "And for a widget shop? Who writes widgets in Texas?"
    assert inferred_states(("US-TX",), said, PLACES, NAMES) == ()


def test_an_earlier_place_does_not_stop_a_follow_up() -> None:
    """Texas was named in the earlier question and not read now: only this question's words count."""
    assert what_to_ask(_asked(("US-OK",)), "What about Oklahoma?", _ref()) is None
    assert what_to_ask(_asked(("US-OK",)), "Widgets in Texas? What about Oklahoma?", _ref())


def test_a_broad_business_offers_printed_names_and_does_not_stop() -> None:
    ask = what_to_ask(_asked(phrases=("widgets",)), "Who writes widgets?", _ref(BROAD))
    assert ask is not None and not ask.stops
    assert 0 < len(ask.options) <= 5
    assert set(ask.options) <= {label for _, label in BROAD}  # copied as printed, never made up


def test_a_narrow_business_asks_nothing() -> None:
    assert what_to_ask(_asked(phrases=("widget repair",)), "widget repair?", _ref()) is None


def test_a_missed_place_is_asked_before_the_business() -> None:
    ask = what_to_ask(_asked(phrases=("widgets",)), "Widgets in Ontario?", _ref(BROAD))
    assert ask is not None and ask.stops and "Ontario" in ask.text


def test_an_outside_question_asks_nothing() -> None:
    """Not insurance: the fixed reply stands, even when a place it names was not read."""
    outside = Asked(None, (), (), (), intent="outside")
    assert what_to_ask(outside, "What is the weather in Texas?", _ref()) is None


def test_a_carrier_we_do_not_hold_named_after_a_state_is_not_a_place() -> None:
    """Not in CARRIERS, so only the reading's carrier_as_written says it is a name, not a place."""
    said = "Does Oklahoma Widget Casualty write widgets in Texas?"
    asked = Asked(None, ("US-TX",), (), (), unknown_carrier="Oklahoma Widget Casualty")
    assert what_to_ask(asked, said, _ref()) is None


def test_a_word_in_capitals_that_is_a_code_never_stops_the_answer() -> None:
    """ "ON" in a question typed in capitals is a word, not Ontario: only a full name stops."""
    assert what_to_ask(_asked(("US-TX",)), "WHO WRITES WIDGETS ON A BOP IN TEXAS", _ref()) is None
