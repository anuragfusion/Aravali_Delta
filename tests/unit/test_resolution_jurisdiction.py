"""The ordered list in docs/07-resolution.md, branch by branch: recency, specificity, restrictiveness,
confidence, otherwise unresolved. Within one authority level only."""

from datetime import date

import pytest

from core.resolution.jurisdiction import applies, compare, decide_within_level
from tests.unit.resolution_builders import KEY, st


def winner(*stmts):
    r = decide_within_level(stmts)
    return r.winner.statement_id if r.winner else None


# --- applicability: a statement joins only when it covers the subject key -----------------------


def test_a_state_statement_applies_to_that_state_only():
    assert applies(st(jurisdiction="US-TX"), KEY)
    assert not applies(st(jurisdiction="US-OK"), KEY)  # a neighbour is never inferred


def test_a_national_statement_applies_to_every_state():
    assert applies(st(coverage="national", jurisdiction=None), KEY)


def test_an_unresolved_scope_never_applies_to_a_state():  # invariant 2
    assert not applies(st(coverage="unresolved", jurisdiction=None), KEY)


def test_lob_and_class_must_match_or_be_absent_on_the_statement():
    assert applies(st(class_label=None), KEY)  # LOB-level statement scopes the class
    assert applies(st(lob=None, class_label=None), KEY)
    assert not applies(st(lob="WC"), KEY)
    assert not applies(st(class_label="plumbing"), KEY)


def test_another_carrier_never_applies():
    assert not applies(st(carrier="carrier-B"), KEY)


# --- step 1: recency -----------------------------------------------------------------------------


def test_newer_statement_wins_even_when_it_is_less_restrictive():
    # the 2025 "restricted" must not outrank the 2026 "target" for ever (docs/07)
    old = st("old", "restricted", on=date(2025, 3, 1))
    new = st("new", "target", on=date(2026, 3, 1))
    assert winner(old, new) == "new"


def test_a_missing_date_loses_to_any_dated_statement():
    assert (
        winner(st("none", "target", on=None), st("dated", "declined", on=date(2020, 1, 1)))
        == "dated"
    )


def test_a_month_precision_date_equals_any_day_inside_it():
    month = st("m", "target", on=date(2026, 3, 1), precision="month")
    day = st("d", "restricted", on=date(2026, 3, 20))
    # equal at the coarser precision, so recency does not decide; restrictiveness does
    assert winner(month, day) == "d"


def test_a_year_precision_date_loses_to_a_later_year_and_ties_inside_its_year():
    year = st("y", "target", on=date(2026, 1, 1), precision="year")
    assert winner(year, st("later", "restricted", on=date(2027, 1, 1))) == "later"
    assert winner(year, st("in", "restricted", on=date(2026, 11, 5))) == "in"  # tie -> restrictive


def test_an_inferred_date_loses_to_a_stated_one_only_when_the_dates_are_equal():
    stated = st("stated", "target", on=date(2026, 1, 1))
    inferred_same = st("inf", "declined", on=date(2026, 1, 1), inferred=True)
    assert winner(stated, inferred_same) == "stated"  # equal dates: stated wins over "declined"
    inferred_newer = st("inf2", "declined", on=date(2026, 6, 1), inferred=True)
    assert winner(stated, inferred_newer) == "inf2"  # otherwise compared as given


# --- step 2: specificity, when dates are equal --------------------------------------------------


def test_state_beats_national_on_equal_dates():
    nat = st("nat", "declined", coverage="national", jurisdiction=None)
    state = st("state", "target")
    assert winner(nat, state) == "state"


def test_program_beats_entity_and_class_beats_lob_on_equal_dates():
    assert winner(st("e", "declined"), st("p", "target", program="prog-1")) == "p"
    assert winner(st("lob", "declined", class_label=None), st("cls", "target")) == "cls"


def test_recency_and_specificity_disagreeing_returns_both_unresolved():
    newer_national = st(
        "nat", "target", coverage="national", jurisdiction=None, on=date(2026, 6, 1)
    )
    older_state = st("state", "declined", on=date(2026, 1, 1))
    r = decide_within_level([newer_national, older_state])
    assert r.winner is None
    assert {s.statement_id for s in r.tied} == {"nat", "state"}


# --- step 3: restrictiveness, when dates and specificity are equal -----------------------------


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("target", "acceptable", "acceptable"),
        ("acceptable", "restricted", "restricted"),
        ("restricted", "declined", "declined"),
        ("target", "declined", "declined"),
    ],
)
def test_the_more_restrictive_appetite_wins(a, b, expected):
    assert winner(st("a", a), st("b", b)) == ("a" if a == expected else "b")


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [("active", "restricted", "restricted"), ("restricted", "withdrawn", "withdrawn")],
)
def test_the_more_restrictive_status_wins(a, b, expected):
    r = decide_within_level([st("a", a, axis="status"), st("b", b, axis="status")])
    assert r.winner.value == expected


def test_not_filed_has_no_position_and_never_wins():
    r = decide_within_level(
        [st("nf", "not_filed", axis="status"), st("ok", "active", axis="status")]
    )
    assert r.winner.statement_id == "ok"


def test_a_hedged_statement_is_less_restrictive_than_the_same_unhedged_one():
    assert winner(st("hedged", "declined", hedged=True), st("plain", "declined")) == "plain"


def test_hedging_never_outweighs_a_different_level_of_restriction():
    assert winner(st("hedged", "declined", hedged=True), st("plain", "restricted")) == "hedged"


def test_unknown_has_no_position_and_never_wins():
    r = decide_within_level([st("u", "unknown"), st("t", "target")])
    assert r.winner.statement_id == "t"


# --- step 4 and 5: confidence only inside one method, otherwise unresolved ----------------------


def test_confidence_decides_between_the_same_method():
    a = st("a", "target", confidence=0.9, method="deterministic")
    b = st("b", "target", confidence=0.7, method="deterministic")
    assert winner(a, b) == "a"


def test_confidence_across_methods_is_not_comparable_so_it_is_unresolved():
    a = st("a", "target", confidence=0.9, method="llm")
    b = st(
        "b", "target", confidence=0.7, method="deterministic", excluded=("US-CA",)
    )  # b excludes a state a does not: they differ, so the tie is real (identical ones agree)
    r = decide_within_level([a, b])
    assert r.winner is None
    assert len(r.tied) == 2


def test_full_tie_is_unresolved_and_not_broken():
    b = st(
        "b", "target", excluded=("US-CA",)
    )  # b excludes a state a does not: they differ, so the tie is real (identical ones agree)
    r = decide_within_level([st("a", "target"), b])
    assert r.winner is None
    assert {s.statement_id for s in r.tied} == {"a", "b"}


# --- the loser is returned with the step that beat it -------------------------------------------


def test_every_loser_is_returned_with_its_reason():
    r = decide_within_level([st("old", "target", on=date(2025, 1, 1)), st("new", "target")])
    assert [(x.statement.statement_id, x.reason) for x in r.losers] == [("old", "recency")]


def test_compare_names_the_step_that_decided():
    c = compare(st("a", "declined"), st("b", "target"))
    assert (c.outcome, c.step) == ("a", "restrictiveness")


def test_empty_input_gives_an_empty_result():
    r = decide_within_level([])
    assert r.winner is None
    assert r.tied == ()
    assert r.losers == ()


# --- specificity is one fixed order: jurisdiction > class > LOB > program (owner, 2026-12-07) ----


def test_state_lob_level_beats_national_class_level_on_equal_dates():
    # "we write roofing nationally" vs "in Texas we write no contractors": Texas wins for Texas roofing
    national_class = st("nat", "target", coverage="national", jurisdiction=None)
    texas_lob = st("tx", "declined", class_label=None)
    assert winner(national_class, texas_lob) == "tx"


def test_class_beats_program_and_lob_beats_program():
    assert (
        winner(st("cls", "declined"), st("prog", "target", class_label=None, program="p")) == "cls"
    )
    assert (
        winner(
            st("lob", "declined", class_label=None),
            st("prog", "target", lob=None, class_label=None, program="p"),
        )
        == "lob"
    )


def test_specificity_never_ties_for_statements_that_differ_in_scope():
    c = compare(st("a", "target", program="p", class_label=None), st("b", "target"))
    assert (c.outcome, c.step) == ("b", "specificity")  # class outranks program


def test_the_order_lives_in_one_named_constant():
    from core.resolution.jurisdiction import SPECIFICITY_ORDER

    assert SPECIFICITY_ORDER == ("jurisdiction", "class", "lob", "program")


# --- not_applicable joins steps 1, 2 and 4; step 3 cannot compare it (owner, 2026-12-07) ---------


def test_not_applicable_has_a_date_and_recency_decides():
    na = st("na", "not_applicable", on=date(2026, 6, 1))
    old = st("old", "target", on=date(2026, 1, 1))
    r = decide_within_level([na, old])
    assert r.winner.statement_id == "na"
    assert r.flags == ("applicability_conflict",)  # flagged although recency decided


def test_not_applicable_loses_to_a_newer_appetite_and_is_still_flagged():
    r = decide_within_level([st("na", "not_applicable"), st("new", "target", on=date(2026, 6, 1))])
    assert (r.winner.statement_id, r.flags) == ("new", ("applicability_conflict",))


def test_specificity_applies_to_not_applicable():
    na = st("na", "not_applicable", coverage="national", jurisdiction=None)
    assert winner(na, st("state", "target")) == "state"


def test_when_only_restrictiveness_is_left_not_applicable_is_unresolved_with_a_flag():
    r = decide_within_level([st("na", "not_applicable"), st("d", "declined")])
    assert r.winner is None
    assert {s.statement_id for s in r.tied} == {"na", "d"}
    assert r.flags == ("applicability_conflict",)


def test_confidence_applies_to_not_applicable():
    na = st("na", "not_applicable", confidence=0.9, method="m")
    other = st("t", "target", confidence=0.5, method="m")
    assert winner(na, other) == "na"


def test_two_not_applicable_statements_are_not_a_conflict():
    r = decide_within_level(
        [st("a", "not_applicable"), st("b", "not_applicable", on=date(2025, 1, 1))]
    )
    assert (r.winner.statement_id, r.flags) == ("a", ())


def test_two_undated_statements_tie_on_recency_and_fall_to_restrictiveness():
    assert winner(st("a", "target", on=None), st("b", "declined", on=None)) == "b"
