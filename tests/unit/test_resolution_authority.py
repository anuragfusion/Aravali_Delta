"""Fact axis: level 2 (carrier to agency) beats level 3 (published) before anything else, recency
does not cross levels, agency_sop never appears (invariant 19), not_applicable is terminal within its
level only (ADR 0029 item 9)."""

from datetime import date

import pytest

from core.resolution.authority import resolve_fact
from tests.unit.resolution_builders import KEY, st

L2, L3 = "carrier_to_agency", "carrier_published"


def test_level_2_beats_level_3_even_when_older():
    # a 2023 email to this agency still beats a 2026 published guide (docs/07, in verify.md)
    email = st("email", "declined", level=L2, on=date(2023, 1, 1))
    guide = st("guide", "target", level=L3, on=date(2026, 1, 1))
    v = resolve_fact(KEY, [guide, email])
    assert (v.state, v.winner.statement_id) == ("decided", "email")


def test_the_losing_level_is_returned_with_authority_as_the_reason():
    v = resolve_fact(KEY, [st("email", "declined", level=L2), st("guide", "target", level=L3)])
    assert [(x.statement.statement_id, x.reason) for x in v.losers] == [("guide", "authority")]


def test_level_3_is_the_baseline_when_no_level_2_exists():
    v = resolve_fact(KEY, [st("guide", "target", level=L3)])
    assert (v.state, v.winner.statement_id) == ("decided", "guide")


def test_inside_a_level_the_ordered_list_applies():
    v = resolve_fact(
        KEY, [st("old", "declined", on=date(2024, 1, 1)), st("new", "target", on=date(2026, 1, 1))]
    )
    assert v.winner.statement_id == "new"


def test_a_national_statement_decides_when_the_state_statement_does_not_exist():
    v = resolve_fact(KEY, [st("nat", "acceptable", coverage="national", jurisdiction=None)])
    assert (v.state, v.winner.statement_id) == ("decided", "nat")


def test_a_statement_for_another_state_does_not_apply():
    v = resolve_fact(KEY, [st("ok", "target", jurisdiction="US-OK")])
    assert v.state == "not_established"
    assert v.winner is None


def test_agency_sop_is_refused_on_the_fact_axis():
    with pytest.raises(ValueError, match="agency_sop"):
        resolve_fact(KEY, [st("x", "target", level="agency_sop")])


def test_unknown_is_no_information_and_never_overrides_a_stated_level_3():
    # a level-2 row that says only "unknown" must not erase the published position (invariant 17)
    v = resolve_fact(KEY, [st("u", "unknown", level=L2), st("guide", "target", level=L3)])
    assert v.winner.statement_id == "guide"
    assert ("u", "no_information") in [(x.statement.statement_id, x.reason) for x in v.losers]


def test_only_unknown_statements_establish_nothing():
    v = resolve_fact(KEY, [st("u", "unknown")])
    assert v.state == "not_established"
    assert v.winner is None


def test_two_levels_unresolved_inside_the_winning_level_stays_unresolved():
    b = st(
        "b", "target", level=L2, excluded=("US-CA",)
    )  # b excludes a state a does not: they differ, so the tie is real (identical ones agree)
    v = resolve_fact(KEY, [st("a", "target", level=L2), b])
    assert v.state == "unresolved"
    assert {s.statement_id for s in v.tied} == {"a", "b"}


# --- not_applicable -----------------------------------------------------------------------------


def test_not_applicable_is_returned_as_found_and_is_not_a_gap():
    v = resolve_fact(KEY, [st("na", "not_applicable")])
    assert (v.state, v.winner.statement_id) == ("not_applicable", "na")


def test_a_level_2_statement_beats_a_published_not_applicable():
    v = resolve_fact(KEY, [st("na", "not_applicable", level=L3), st("mail", "target", level=L2)])
    assert (v.state, v.winner.statement_id) == ("decided", "mail")


def test_a_level_2_not_applicable_beats_a_published_target():
    v = resolve_fact(KEY, [st("na", "not_applicable", level=L2), st("guide", "target", level=L3)])
    assert (v.state, v.winner.statement_id) == ("not_applicable", "na")


def test_empty_input_gives_not_established():
    v = resolve_fact(KEY, [])
    assert (v.state, v.winner, v.losers, v.tied) == ("not_established", None, (), ())


def test_not_applicable_against_only_restrictiveness_is_unresolved_not_a_verdict():
    v = resolve_fact(KEY, [st("na", "not_applicable"), st("d", "declined")])
    assert (v.state, v.winner) == ("unresolved", None)
    assert v.flags == ("applicability_conflict",)


def test_a_lone_not_applicable_carries_no_flag():
    assert resolve_fact(KEY, [st("na", "not_applicable")]).flags == ()
