"""Places a model pointed at, checked in code (combined reading trial, plan 2026-12-13): a name is kept only if
it is printed in the evidence, and becomes a code only through the jurisdiction reference table. The
sentences are synthetic ("widgets"); the geography is the seed table's."""

import pytest

from core.enrichment.place_scope import places_for
from core.enrichment.reference import Jur, Reference
from core.parsing.structure_types import Place
from seeds.jurisdictions import jurisdiction_rows

pytestmark = pytest.mark.unit
REF = Reference(
    tuple(Jur(r["code"], r["country"], r["name"], r["kind"]) for r in jurisdiction_rows())
)


def one(
    names: list[str],
    evidence: str,
    effect: str = "restricted",
    scope: str = "listed",
    partial: str | None = None,
):  # type: ignore[no-untyped-def]
    place = Place(tuple(names), effect, scope, partial, ("T1",), ("T2",))
    kept, rejected = places_for([place], lambda _ids: evidence, REF)
    return kept, rejected


def test_codes_printed_in_the_evidence_are_kept() -> None:
    kept, _ = one(["AZ", "CO", "TX"], "AZ, CO, TX: No new widgets.")
    assert kept[0].codes == ("US-AZ", "US-CO", "US-TX") and kept[0].effect == "restricted"


def test_full_names_map_through_the_reference_table() -> None:
    kept, _ = one(
        ["Alaska", "New York"], "Not currently available in Alaska and New York.", "excluded"
    )
    assert kept[0].codes == ("US-AK", "US-NY")


def test_a_name_that_is_not_printed_rejects_the_place() -> None:
    kept, rejected = one(["Texas"], "No widgets in Ohio.")
    assert kept == [] and rejected[0].reason == "name not printed in the evidence: Texas"


def test_part_of_a_state_never_becomes_the_whole_state() -> None:
    kept, _ = one(
        ["New York"],
        "*Program not available on Long Island in New York",
        "excluded",
        partial="Long Island",
    )
    assert kept[0].codes == ("US-NY",) and kept[0].partial == "Long Island"


def test_a_partial_area_that_is_not_printed_rejects_the_place() -> None:
    kept, rejected = one(
        ["New York"], "Not available in New York", "excluded", partial="Long Island"
    )
    assert kept == [] and rejected[0].reason.startswith("partial area not printed")


def test_a_printed_name_that_is_no_jurisdiction_is_reported_not_guessed() -> None:
    kept, _ = one(["Gulf Coast", "TX"], "Gulf Coast and TX: limited widgets")
    assert kept[0].codes == ("US-TX",) and kept[0].unresolved == ("Gulf Coast",)


def test_nothing_resolvable_rejects_the_place() -> None:
    kept, rejected = one(["Gulf Coast"], "Gulf Coast: limited widgets")
    assert kept == [] and rejected[0].reason == "no jurisdiction named"


def test_all_states_is_the_fifty_and_the_district_is_left_open() -> None:
    kept, _ = one([], "Available in all 50 states", "applies", scope="all")
    assert len(kept[0].codes) == 50 and "US-DC" not in kept[0].codes
    assert kept[0].note == "District of Columbia not decided (ruling R8)"


def test_all_except_the_listed() -> None:
    kept, _ = one(
        ["CA"], "Other than CA: widgets in appetite", "applies", scope="all_except_listed"
    )
    assert len(kept[0].codes) == 49 and "US-CA" not in kept[0].codes


def test_a_two_letter_code_must_be_printed_as_a_code() -> None:
    kept, rejected = one(["IN"], "Widgets written in most places")
    assert kept == [] and rejected[0].reason == "name not printed in the evidence: IN"


def test_a_code_is_printed_when_its_full_name_is() -> None:
    kept, _ = one(["AK", "NY"], "Not currently available in Alaska and New York.", "excluded")
    assert kept[0].codes == ("US-AK", "US-NY")
