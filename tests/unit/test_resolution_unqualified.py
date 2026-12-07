"""A guide that never names its states (jurisdiction mode unknown / varies_unspecified) still says what
it writes for a class and line. That is a verdict WITHOUT a jurisdiction: shown with the qualifier
`not_established`, never as a state-confirmed answer, and never counted as "writes in TX" (invariant 2:
unknown jurisdiction is never all jurisdictions, but it need not be useless). Owner ruling 2026-12-07."""

from core.models.resolution import CarrierState, Fit, Placement, Recommendation
from core.resolution.authority import resolve_fact
from core.resolution.gaps import find_gap
from core.resolution.multistate import fact_label, resolve_multistate
from tests.unit.resolution_builders import KEY, st

NONE_NAMED = {"coverage": "unresolved", "jurisdiction": None}


def unnamed(sid="u", value="target", **kw):
    return st(sid, value, **NONE_NAMED, **kw)


def test_a_row_with_no_states_gives_its_appetite_marked_not_established():
    v = resolve_fact(KEY, [unnamed("the-row")])
    assert (v.state, v.winner.statement_id) == ("decided", "the-row")
    assert v.jurisdiction_status == "not_established"


def test_a_state_confirmed_verdict_says_confirmed():
    v = resolve_fact(KEY, [st("s", "target")])
    assert (v.state, v.jurisdiction_status) == ("decided", "confirmed")


def test_no_verdict_at_all_has_no_jurisdiction_status():
    v = resolve_fact(KEY, [])
    assert (v.state, v.jurisdiction_status) == ("not_established", None)


def test_a_confirmed_row_for_the_subject_beats_the_unqualified_one_even_if_it_is_less_restrictive():
    # TX declined is CONFIRMED; "target, states not named" must not override or sit beside it
    v = resolve_fact(KEY, [unnamed("u", "target"), st("tx", "declined")])
    assert (v.winner.statement_id, v.jurisdiction_status) == ("tx", "confirmed")
    assert all(lo.statement.statement_id != "u" for lo in v.losers)


def test_a_confirmed_row_for_ANOTHER_state_does_not_confirm_this_one():
    ca = st("ca", "target", jurisdiction="US-CA")
    v = resolve_fact(KEY, [ca, unnamed("u")])
    assert (v.winner.statement_id, v.jurisdiction_status) == ("u", "not_established")


def test_an_unqualified_row_for_another_line_or_class_or_carrier_is_not_used():
    assert resolve_fact(KEY, [unnamed(lob="WC")]).state == "not_established"
    assert resolve_fact(KEY, [unnamed(class_label="plumbing")]).state == "not_established"
    assert resolve_fact(KEY, [unnamed(carrier="carrier-B")]).state == "not_established"


def test_two_unqualified_rows_that_disagree_stay_unresolved_never_merged():
    v = resolve_fact(KEY, [unnamed("a", "target"), unnamed("b", "declined", on=None)])
    assert v.jurisdiction_status == "not_established"
    assert v.state in ("decided", "unresolved")  # the ordinary rules decide; the qualifier stays


def test_an_unknown_value_is_still_no_information_even_without_states():
    v = resolve_fact(KEY, [unnamed(value="unknown")])
    assert (v.state, v.jurisdiction_status) == ("not_established", None)


def test_an_all_states_except_row_is_not_made_into_an_unqualified_answer():
    # a different expression (it names an exclusion): the carve-out rules own it, not this path
    row = st("x", "target", **NONE_NAMED, excluded=("US-OK",))
    assert resolve_fact(KEY, [row]).state == "not_established"


def test_an_unqualified_row_is_not_a_gap():
    assert find_gap(KEY, [unnamed()], []) is None


def test_an_unqualified_row_of_unknown_value_is_still_scope_unresolved():
    assert find_gap(KEY, [unnamed(value="unknown")], []).code == "scope_unresolved"


# --- multi-state: unconfirmed is its own key, never in the intersection ---------------------------

GOOD = Placement("held", "held", "held", "direct", "admitted", ())
NO_RULE = Recommendation("no_rule", (), "", (), ())
FIT = Fit("not_evaluable", ("no_profile",))


def state(carrier, juris, *stmts):
    from core.models.resolution import SubjectKey

    k = SubjectKey(carrier, juris, "GL", "roofing")
    return CarrierState(carrier, juris, resolve_fact(k, list(stmts)), NO_RULE, GOOD, FIT, None)


def test_the_label_names_an_unconfirmed_verdict_as_such():
    assert fact_label(resolve_fact(KEY, [unnamed()])) == "writes_unconfirmed"
    assert fact_label(resolve_fact(KEY, [st("s", "target")])) == "writes"


def test_an_unconfirmed_state_is_not_in_the_intersection_and_is_listed_under_unconfirmed():
    rows = [
        state("carrier-A", "US-TX", unnamed("a")),
        state("carrier-A", "US-CA", st("a2", "target", jurisdiction="US-CA")),
        state("carrier-B", "US-TX", st("b", "target", carrier="carrier-B")),
        state("carrier-B", "US-CA", st("b2", "target", carrier="carrier-B", jurisdiction="US-CA")),
    ]
    m = resolve_multistate(rows, "request")
    assert m.intersection == ("carrier-B",)  # A's TX is not established: A is not "in all states"
    assert m.unconfirmed == {"carrier-A": ("US-TX",)}
    assert m.writes_in["carrier-A"] == ("US-CA",)  # confirmed states only
    assert m.order[0] == "carrier-B"


def test_a_carrier_with_nothing_unconfirmed_has_no_entry():
    m = resolve_multistate(
        [state("carrier-B", "US-TX", st("b", "target", carrier="carrier-B"))], "request"
    )
    assert m.unconfirmed == {}
