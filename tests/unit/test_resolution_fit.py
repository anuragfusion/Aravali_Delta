"""Underwriting fit is not placement (ADR 0029). Anything missing is `not_evaluable` with a reason:
never `fits` by default, never `outside` by guess (invariant 17)."""

from decimal import Decimal as D

from core.models.resolution import Bands, Predicate, Profile
from core.resolution.fit import underwriting_fit


def prof(**facts):
    return Profile(facts={k: D(str(v)) for k, v in facts.items()})


def test_no_profile_is_not_evaluable():
    f = underwriting_fit(None, Bands(revenue_max=D(5_000_000)), [])
    assert (f.status, f.reasons) == ("not_evaluable", ("no_profile",))


def test_no_bands_and_no_predicates_is_not_evaluable_never_fits():
    f = underwriting_fit(prof(revenue=1), Bands(), [])
    assert (f.status, f.reasons) == ("not_evaluable", ("no_bands",))


def test_inside_every_band_fits():
    f = underwriting_fit(
        prof(revenue=2_000_000, tiv=900_000),
        Bands(revenue_min=D(1_000_000), revenue_max=D(5_000_000), tiv_max=D(1_000_000)),
        [],
    )
    assert (f.status, f.reasons) == ("fits", ())


def test_one_band_broken_is_outside_and_says_which():
    f = underwriting_fit(prof(revenue=9_000_000), Bands(revenue_max=D(5_000_000)), [])
    assert (f.status, f.reasons) == ("outside", ("revenue_above_max",))


def test_band_ends_are_inclusive():  # VERIFY: no guide says whether "up to $5M" includes $5M
    f = underwriting_fit(prof(revenue=5_000_000), Bands(revenue_max=D(5_000_000)), [])
    assert f.status == "fits"


def test_a_band_with_a_missing_profile_field_is_not_evaluable():
    f = underwriting_fit(prof(revenue=1), Bands(tiv_max=D(10)), [])
    assert (f.status, f.reasons) == ("not_evaluable", ("profile_missing:tiv",))


def test_an_outside_finding_is_conclusive_even_when_another_check_cannot_run():
    f = underwriting_fit(
        prof(revenue=9_000_000), Bands(revenue_max=D(5_000_000), tiv_max=D(10)), []
    )
    assert f.status == "outside"
    assert "profile_missing:tiv" in f.reasons


def test_a_null_band_end_is_no_limit_not_zero():
    assert (
        underwriting_fit(prof(revenue=10**12), Bands(tiv_min=None, revenue_min=D(1)), []).status
        == "fits"
    )


def test_predicates_apply_against_the_profile():
    p = Predicate(kind="years_in_business", operator="gte", value=D(3), units=None)
    assert underwriting_fit(prof(years_in_business=5), Bands(), [p]).status == "fits"
    f = underwriting_fit(prof(years_in_business=1), Bands(), [p])
    assert (f.status, f.reasons) == ("outside", ("years_in_business_gte",))


def test_an_unknown_operator_or_unit_is_not_evaluable_never_guessed():
    odd = Predicate(kind="revenue", operator="roughly", value=D(1), units=None)
    assert underwriting_fit(prof(revenue=1), Bands(), [odd]).reasons == (
        "unsupported_predicate:revenue",
    )
    eur = Predicate(kind="revenue", operator="lte", value=D(1), units="EUR")
    assert underwriting_fit(prof(revenue=1), Bands(), [eur]).status == "not_evaluable"


def test_empty_inputs_give_not_evaluable_and_nothing_else():
    assert underwriting_fit(Profile(facts={}), Bands(), []).status == "not_evaluable"
