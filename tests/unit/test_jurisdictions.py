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
    assert "US-OR" not in codes("We write CA OR TX accounts")  # "OR" is the conjunction here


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


@pytest.mark.parametrize(
    "text",
    [
        "All products may not be available in all states",
        "Not available in all states.",
        "Coverage may be offered in all states, subject to underwriting.",
        "We do not write nationwide.",
        "Appetite varies; it is not the case that we write all states",
    ],
)
def test_a_hedged_or_negated_all_states_is_never_read_as_coverage_everywhere(text: str) -> None:
    r = resolve(text, REF, US)
    assert r.mode == "varies_unspecified" and r.jurisdictions == ()
    assert r.evidence


def test_states_named_where_appetite_differs_are_not_states_it_writes() -> None:
    """Real text from a carrier guide: the three states are where appetite DIFFERS."""
    r = resolve("Appetite differs in CA, FL & NY - and may vary in other locations.", REF, US)
    assert r.mode == "varies_unspecified" and r.jurisdictions == ()


def test_a_plain_all_states_still_expands() -> None:
    assert len(resolve("We write in all states.", REF, US).jurisdictions) == 51
    assert len(resolve("Available nationwide.", REF, US).jurisdictions) == 51


@pytest.mark.parametrize(
    "text",
    [
        "AmTrust is AmTrust Financial Services, Inc., located at 59 Maiden Lane, New York, NY 10038.",
        "One Tower Square, Hartford, CT 06183 This material does not amend any policy.",
        "Includes diagnostic imaging of patients using X-rays, computer tomography (CT scan).",
        "Advertising & PR",
        "Payments by check, mailed to Dallas, TX",
    ],
)
def test_an_address_or_an_incidental_mention_is_not_a_statement_of_where_a_carrier_writes(
    text: str,
) -> None:
    """Real fragments from carrier guides. Each named a state and none said it writes there."""
    r = resolve(text, REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()


def test_a_wrapped_list_of_states_a_product_is_not_available_in_is_never_an_inclusion() -> None:
    text = "Auto Service\n*BOP not available in: AK, CA, FL, HI, MA, MD, NJ, NY, NC, PA, RI, TX, WA. Wholesale"
    r = resolve(text, REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()
    assert "US-TX" in r.exclusions and "US-NY" in r.exclusions


def test_states_in_a_row_or_table_note_qualify_the_note_not_the_whole_chunk() -> None:
    """Two lines of business, two state lists: merging them says each line is in every state."""
    text = (
        "Roofing - WC: Preferred.\nRoofing - GL: Preferred.\n"
        "Row note: WC available: AZ, ND, NV, OH, WA, WY only | GL available in CA, CO, IL, GA"
    )
    r = resolve(text, REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()
    assert set(r.note_mentions) == {"US-AZ", "US-ND", "US-NV", "US-OH", "US-WA", "US-WY",
                                    "US-CA", "US-CO", "US-IL", "US-GA"}  # fmt: skip


def test_a_state_in_a_clause_that_says_something_about_availability_is_still_read() -> None:
    assert codes("Written in Texas.") == ("US-TX",)
    assert codes("Eligible: California, Oregon") == ("US-CA", "US-OR")
    assert codes("Appetite in NJ, NY and PA") == ("US-NJ", "US-NY", "US-PA")


def test_a_writing_company_is_an_insurer_not_a_statement_of_where_it_writes() -> None:
    r = resolve(
        "State disclaimer information, including Texas and Washington writing companies.", REF, US
    )
    assert r.mode == "unknown" and r.jurisdictions == ()


def test_a_note_that_follows_a_statement_on_the_same_line_is_still_a_note() -> None:
    """Real shape: statement text, then 'Row note: ...' on the SAME line."""
    text = "Roofing - WC: Preferred. Class note: x. Row note: WC available: AZ and NV only | GL available in CA"
    r = resolve(text, REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()
    assert set(r.note_mentions) == {"US-AZ", "US-NV", "US-CA"}


@pytest.mark.parametrize(
    "text",
    [
        "Appetite Guide - New York City",
        "Written in Kansas City",
        "We write in Oklahoma City and nearby",
        "Available in Washington County only",
        "Appetite Guide - New York State (excludes NYC)",
        "Eligible in Texas (excluding Harris County)",
    ],
)
def test_a_city_or_county_or_a_state_with_an_exclusion_is_not_read_as_the_whole_state(
    text: str,
) -> None:
    """Real: Hartford has a "New York City" guide and a "New York State (excludes NYC)" guide. Reading
    either as US-NY claims all of New York. A part of a state is not the state: unresolved, a gap."""
    r = resolve(text, REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()


def test_the_whole_state_is_still_read_when_nothing_narrows_it() -> None:
    assert codes("Written in Kansas.") == ("US-KS",)
    assert codes("Written in Texas only.") == ("US-TX",)
    assert codes("Appetite Guide - Arizona") == ("US-AZ",)
    assert codes("Appetite Guide - New York State") == ("US-NY",)


def test_a_negation_after_the_list_refuses_the_states_as_one_before_it_does() -> None:
    """VERIFY rule (docs/verify.md): a state in a clause with a negation word is refused. The word may
    follow the list: "MO, NY, CA not yet available" names states the carrier does NOT write."""
    r = resolve("MO, NY, CA, ID, NE, LA not yet available", REF, US)
    assert r.mode == "unknown" and r.jurisdictions == ()
    assert r.exclusions == ("US-CA", "US-ID", "US-LA", "US-MO", "US-NE", "US-NY")
    eligible = resolve("MO and NY are not eligible.", REF, US)
    assert eligible.jurisdictions == () and eligible.exclusions == ("US-MO", "US-NY")


def test_a_trailing_negation_refuses_whatever_comes_before_it_in_the_clause() -> None:
    text = "Quota share available in most states • MO, NY, CA not yet available (non-admitted is an option)"
    r = resolve(text, REF, US)
    assert r.jurisdictions == () and set(r.exclusions) == {"US-CA", "US-MO", "US-NY"}


def test_a_negation_later_in_the_clause_refuses_only_what_it_follows() -> None:
    r = resolve("MO and NY available, but not Texas.", REF, US)  # a lone code needs a cue
    assert r.jurisdictions == ("US-MO", "US-NY") and r.exclusions == ("US-TX",)


def test_a_negation_in_the_next_sentence_refuses_nothing_here() -> None:
    r = resolve("Available in MO and NY. Not all classes qualify.", REF, US)
    assert r.jurisdictions == ("US-MO", "US-NY") and r.exclusions == ()


def test_states_followed_by_availability_alone_are_still_an_inclusion() -> None:
    r = resolve("MO and NY available now.", REF, US)
    assert r.mode == "explicit_inclusion" and r.jurisdictions == ("US-MO", "US-NY")


# ADR 0057: a licence is not appetite (owner ruling 2026-12-14), and a bare "nationwide" is a
# statement of coverage only when its clause says so.
@pytest.mark.parametrize(
    "text",
    [
        "a Chicago, Illinois property and casualty insurer licensed in all 50 states and the District"
        " of Columbia.",
        "Admitted in all 50 states.",
        "We are licensed in TX and CA.",
        "Admitted in NY and NJ.",
    ],
)
def test_a_licence_is_never_read_as_where_the_carrier_writes(text: str) -> None:
    assert resolve(text, REF, US).jurisdictions == ()


def test_a_licence_beside_a_statement_of_coverage_still_reads_the_coverage() -> None:
    assert codes("Licensed and available in TX and CA.") == ("US-CA", "US-TX")
    assert len(codes("Admitted carrier; we write in all states.")) == 51


@pytest.mark.parametrize(
    "text",
    [
        "Recent Success: Nationwide equipment hauler with multiple Out of Appetite: APD | Cargo",
        "Nationwide Mutual Insurance Company",
        "A nationwide trucking fleet of 40 units",
    ],
)
def test_a_bare_nationwide_that_states_no_coverage_sets_no_states(text: str) -> None:
    assert resolve(text, REF, US).jurisdictions == ()


def test_nationwide_with_availability_or_an_exception_is_still_coverage() -> None:
    assert len(codes("Available nationwide.")) == 51
    assert len(codes("We write nationwide.")) == 51
    r = resolve("Nationwide except NY.", REF, US)
    assert (
        r.mode == "explicit_exclusion" and len(r.jurisdictions) == 50 and r.exclusions == ("US-NY",)
    )


def test_out_of_appetite_is_not_availability() -> None:
    assert resolve("Out of appetite: NY, NJ.", REF, US).jurisdictions == ()


def test_a_bare_all_states_line_is_unchanged() -> None:  # the spec's own example (docs/05)
    assert len(codes("All states except OR.")) == 50
