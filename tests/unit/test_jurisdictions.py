"""Jurisdiction modes (docs/05): unknown stays unknown, and an unverified value never expands."""

import pytest

from core.enrichment.jurisdictions import resolve
from core.enrichment.reference import Context, Jur, Reference
from seeds.jurisdictions import jurisdiction_rows

pytestmark = pytest.mark.unit

JURS = tuple(Jur(r["code"], r["country"], r["name"], r["kind"]) for r in jurisdiction_rows())
REF = Reference(JURS)
US, CA = Context(country="US"), Context(country="CA")
TERRITORIES = {"US-PR", "US-GU", "US-VI", "US-AS", "US-MP"}


def codes(text: str, ctx: Context = US, ref: Reference = REF) -> tuple[str, ...]:
    return resolve(text, ref, ctx).jurisdictions


def test_all_states_except_one_is_fifty_codes_states_and_dc_never_territories() -> None:
    r = resolve("We write all states except HI.", REF, US)
    assert r.mode == "explicit_exclusion" and r.exclusions == ("US-HI",)
    assert len(r.jurisdictions) == 50 and "US-HI" not in r.jurisdictions
    assert "US-DC" in r.jurisdictions and not TERRITORIES & set(r.jurisdictions)
    assert r.evidence and "except HI" in r.evidence


def test_all_states_alone_is_fifty_one_and_still_no_territory() -> None:
    r = resolve("Available in all states.", REF, US)
    assert r.mode == "explicit_inclusion" and len(r.jurisdictions) == 51
    assert not TERRITORIES & set(r.jurisdictions)


def test_a_territory_enters_only_when_the_text_names_it() -> None:
    assert codes("Available in Guam and Puerto Rico.") == ("US-GU", "US-PR")


def test_varies_by_state_stores_the_mode_and_an_empty_array() -> None:
    r = resolve("Appetite varies by state.", REF, US)
    assert r.mode == "varies_unspecified" and r.jurisdictions == ()


def test_nothing_stated_is_unknown_with_an_empty_array() -> None:
    r = resolve("Roofing - General Liability: Preferred.", REF, US)
    assert r.mode == "unknown" and r.jurisdictions == () and r.expression is None


def test_named_states_are_an_explicit_inclusion() -> None:
    r = resolve("We write in CA, TX and Florida.", REF, US)
    assert r.mode == "explicit_inclusion" and r.jurisdictions == ("US-CA", "US-FL", "US-TX")


def test_a_state_named_only_to_be_refused_is_never_an_inclusion() -> None:
    r = resolve("Not available in NY or Florida.", REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()
    assert r.exclusions == ("US-FL", "US-NY")
    mixed = resolve("Write in TX but not in NY.", REF, US)
    assert mixed.jurisdictions == ("US-TX",) and mixed.exclusions == ("US-NY",)


def test_a_word_that_is_also_a_state_code_is_not_read_alone() -> None:
    assert codes("Approved OR denied by the underwriter") == ()
    assert codes("Open to OK businesses") == ()
    assert codes("Available in CA, OR, WA") == ("US-CA", "US-OR", "US-WA")
    assert codes("CA OR TX accounts") == ("US-CA", "US-TX")  # "OR" is the conjunction here


def test_abbreviations_are_not_read_without_the_source_country() -> None:
    none = Context()
    assert codes("We write in CA and TX", none) == ()  # California or Canada: not guessed
    assert codes("We write in California and Texas", none) == ("US-CA", "US-TX")


def test_a_longer_name_wins_over_the_name_inside_it() -> None:
    assert codes("Available in West Virginia") == ("US-WV",)


def test_canadian_provinces_are_read_against_canada_and_territories_are_not_implied() -> None:
    r = resolve("All provinces except Quebec", REF, CA)
    assert len(r.jurisdictions) == 9 and "CA-QC" not in r.jurisdictions
    assert not {"CA-NT", "CA-NU", "CA-YT"} & set(r.jurisdictions)


def test_an_exception_that_cannot_be_read_stops_the_expansion() -> None:
    r = resolve("All states except those with coastal exposure.", REF, US)
    assert r.jurisdictions == () and r.mode == "explicit_exclusion"
    assert r.expression and r.note == "an exception could not be read"
    bare = resolve("All states except", REF, US)
    assert bare.jurisdictions == ()


def test_an_ambiguous_exception_code_needs_its_cue_word() -> None:
    assert len(resolve("All states except OR.", REF, US).jurisdictions) == 50


def _verified(lob: str, private: dict[str, bool | None]) -> Reference:
    pm = {(f"US-{k}", lob): v for k, v in private.items()}
    return Reference(JURS, pm)


def test_null_reference_value_is_not_false() -> None:
    """While private_market is NULL, "non-monopolistic" does not expand: not to 51, not to 47."""
    r = resolve("Available in all non-monopolistic states.", REF, Context(country="US", lob="WC"))
    assert r.mode == "all_except" and r.jurisdictions == ()
    assert r.expression and r.note == "reference value not verified"


def test_one_unverified_state_is_enough_to_stop_the_expansion() -> None:
    every = {
        j.code.split("-")[1]: True
        for j in JURS
        if j.country == "US" and j.kind in ("state", "district")
    }
    ref = _verified("WC", every | {"ND": False, "WA": None})
    r = resolve("all non-monopolistic states", ref, Context(country="US", lob="WC"))
    assert r.jurisdictions == () and r.note == "reference value not verified"


def test_a_fully_verified_set_expands_and_leaves_out_the_monopolistic_ones() -> None:
    every = {
        j.code.split("-")[1]: True
        for j in JURS
        if j.country == "US" and j.kind in ("state", "district")
    }
    ref = _verified("WC", every | {"ND": False, "OH": False})
    r = resolve("all non-monopolistic states", ref, Context(country="US", lob="WC"))
    assert len(r.jurisdictions) == 49 and "US-ND" not in r.jurisdictions
    except_form = resolve(
        "All states except monopolistic states", ref, Context(country="US", lob="WC")
    )
    assert except_form.jurisdictions == r.jurisdictions and except_form.mode == "all_except"


def test_no_line_of_business_means_nothing_to_subtract() -> None:
    every = {
        j.code.split("-")[1]: True
        for j in JURS
        if j.country == "US" and j.kind in ("state", "district")
    }
    r = resolve("all non-monopolistic states", _verified("WC", every), US)
    assert r.jurisdictions == ()
