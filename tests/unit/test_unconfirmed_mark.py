"""ADR 0059: a chunk whose carrier's country was not asked about is left out, never a crash. Pure."""

from dataclasses import replace
from uuid import uuid4

import pytest

from core.models.reference import Jur, Reference
from core.models.search import Hit
from core.retrieval.unconfirmed import Places, keep

PLACES = Places({"US": ("US-TX",)}, Reference((Jur("US-TX", "US", "Texas", "state"),)))
HIT = Hit(uuid4(), "global", 1.0, 1, None, "widgets", "p", uuid4(), uuid4(), 1, "carrier_published", 10,
          "unknown", (), "not_evaluated", "not_evaluated", carrier_id=uuid4())  # fmt: skip


@pytest.mark.parametrize(
    "text",
    ["WC not eligible: TX", "Cleaning (excl TX)", "Cleaning (TX specific code)", "Not in TX"],
)
def test_one_state_code_on_its_own_still_names_a_state(text: str) -> None:
    """The ingest reader takes a lone code only after certain words; this list must not miss one."""
    assert keep([replace(HIT, text=text)], PLACES, {HIT.carrier_id: "US"}, set(), 5) == ()


def test_letters_inside_a_word_or_lower_case_are_not_a_state() -> None:
    for text in ("widgets: TXT files", "send a tx: now"):
        assert keep([replace(HIT, text=text)], PLACES, {HIT.carrier_id: "US"}, set(), 5)


def test_a_carrier_of_another_or_no_country_is_left_out_not_a_crash() -> None:
    assert keep([HIT], PLACES, {HIT.carrier_id: "US"}, set(), 5)[0].not_established_for == ("US-TX",)  # fmt: skip
    assert keep([HIT], PLACES, {HIT.carrier_id: "CA"}, set(), 5) == ()
    assert keep([HIT], PLACES, {}, set(), 5) == ()
    assert keep([replace(HIT, carrier_id=None)], PLACES, {}, set(), 5) == ()
