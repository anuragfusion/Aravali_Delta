"""Multi-state (docs/07): a per-state answer, never a merged one; the carrier-by-state matrix; the
intersection first. Where two states disagree, the disagreement is the answer."""

from datetime import date

import pytest

from core.models.resolution import (
    CarrierState,
    Fit,
    Gap,
    Placement,
    Recommendation,
    SopContext,
    SopRule,
    SubjectKey,
)
from core.resolution.authority import resolve_fact
from core.resolution.multistate import choose_jurisdictions, fact_label, resolve_multistate
from core.resolution.sop import apply_sop
from tests.unit.resolution_builders import st

NO_RULE = Recommendation("no_rule", (), "", (), ())
HELD = Placement("held", "held", "held", "direct", "admitted", ())
NOT_REC = Placement("not_recorded", "held", "held", "direct", "admitted", ("licence",))
FIT = Fit("not_evaluable", ("no_profile",))


def key(carrier, juris):
    return SubjectKey(carrier, juris, "GL", "roofing")


def cs(carrier, juris, *stmts, rec=NO_RULE, placement=HELD, gap=None):
    k = key(carrier, juris)
    fact = resolve_fact(k, [s for s in stmts])
    return CarrierState(carrier, juris, fact, rec, placement, FIT, gap)


def w(carrier, juris, value="target", sid=None, **kw):
    return st(sid or f"{carrier}-{juris}", value, carrier=carrier, jurisdiction=juris, **kw)


# --- labels -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "label"),
    [("target", "writes"), ("acceptable", "writes"), ("restricted", "restricted"),
     ("declined", "declines"), ("not_applicable", "not_applicable")],
)  # fmt: skip
def test_fact_labels(value, label):
    assert fact_label(cs("carrier-A", "US-TX", w("carrier-A", "US-TX", value)).fact) == label


def test_unresolved_and_not_established_labels():
    a, b = (
        w("carrier-A", "US-TX", "target", "a"),
        w("carrier-A", "US-TX", "target", "b", excluded=("US-CA",)),
    )  # b excludes a state a does not: they differ, so the tie is real (identical ones agree)
    assert fact_label(cs("carrier-A", "US-TX", a, b).fact) == "unresolved"
    assert fact_label(cs("carrier-A", "US-TX").fact) == "not_established"


# --- the matrix and the intersection ------------------------------------------------------------


def three_of_five():
    states = ["US-CA", "US-NY", "US-OK", "US-TX", "US-WA"]
    return [
        cs(
            "carrier-A",
            j,
            w("carrier-A", j, "target" if j in ("US-CA", "US-NY", "US-TX") else "declined"),
        )
        for j in states
    ]


def test_each_state_keeps_its_own_answer_and_the_disagreement_is_visible():
    m = resolve_multistate(three_of_five(), "request")
    assert m.matrix["carrier-A"]["US-TX"] == "writes"
    assert m.matrix["carrier-A"]["US-OK"] == "declines"  # never collapsed to the majority
    assert len(m.results) == 5


def test_a_carrier_that_writes_in_three_of_five_names_the_three():
    m = resolve_multistate(three_of_five(), "request")
    assert m.writes_in["carrier-A"] == ("US-CA", "US-NY", "US-TX")
    assert m.states == ("US-CA", "US-NY", "US-OK", "US-TX", "US-WA")
    assert m.intersection == ()  # not in all five


def test_the_intersection_is_carriers_that_write_in_every_state():
    states = [
        cs("carrier-A", "US-TX", w("carrier-A", "US-TX")),
        cs("carrier-A", "US-OK", w("carrier-A", "US-OK", "restricted")),  # writes, with conditions
        cs("carrier-B", "US-TX", w("carrier-B", "US-TX")),
        cs("carrier-B", "US-OK", w("carrier-B", "US-OK", "declined")),
    ]
    m = resolve_multistate(states, "request")
    assert m.intersection == ("carrier-A",)
    assert m.order[0] == "carrier-A"  # the intersection leads


def test_an_unresolved_or_unestablished_state_keeps_a_carrier_out_of_the_intersection():
    a, b = (
        w("carrier-A", "US-OK", "target", "a"),
        w("carrier-A", "US-OK", "target", "b", excluded=("US-CA",)),
    )  # b excludes a state a does not: they differ, so the tie is real (identical ones agree)
    states = [cs("carrier-A", "US-TX", w("carrier-A", "US-TX")), cs("carrier-A", "US-OK", a, b)]
    assert resolve_multistate(states, "request").intersection == ()
    states = [cs("carrier-A", "US-TX", w("carrier-A", "US-TX")), cs("carrier-A", "US-OK")]
    assert resolve_multistate(states, "request").intersection == ()


def test_a_licence_gap_in_one_state_does_not_suppress_the_other():
    states = [
        cs("carrier-A", "US-TX", w("carrier-A", "US-TX"), placement=NOT_REC),
        cs("carrier-A", "US-OK", w("carrier-A", "US-OK")),
    ]
    m = resolve_multistate(states, "request")
    by = {r.jurisdiction: r for r in m.results}
    assert by["US-TX"].placement.warnings == ("licence",)
    assert by["US-OK"].placement.warnings == ()
    assert m.intersection == ("carrier-A",)  # placement is a warning, not a fact


def test_the_result_order_is_deterministic():
    states = [cs("carrier-B", "US-TX"), cs("carrier-A", "US-TX"), cs("carrier-A", "US-OK")]
    m = resolve_multistate(states, "request")
    assert [(r.carrier_id, r.jurisdiction) for r in m.results] == [
        ("carrier-A", "US-OK"), ("carrier-A", "US-TX"), ("carrier-B", "US-TX")
    ]  # fmt: skip


# --- both axes, both cited ----------------------------------------------------------------------


def blocked():
    k = key("carrier-A", "US-TX")
    fact = resolve_fact(k, [w("carrier-A", "US-TX", sid="guide")])
    rule = SopRule("sop-1", "carrier_preference", "prohibit", carrier_id="carrier-A",
                   effective_from=date(2026, 1, 1), reason="agency policy")  # fmt: skip
    rec = apply_sop(fact, k, [rule], SopContext(date(2026, 12, 7), 18))
    return CarrierState("carrier-A", "US-TX", fact, rec, HELD, FIT, None)


def test_an_sop_block_stays_in_the_intersection_and_both_axes_are_cited():
    m = resolve_multistate([blocked()], "request")
    assert m.intersection == ("carrier-A",)  # the carrier WOULD write it: the fact axis
    assert m.results[0].recommendation.verdict == "do_not_submit"
    assert {"axis": "recommendation", "winner": "sop-1", "loser": "guide", "reason": "sop_overrides_recommendation"} in [
        dict(c) for c in m.conflicts
    ]  # fmt: skip


def test_a_level2_statement_over_the_guide_is_a_fact_conflict_with_both_cited():
    email = w("carrier-A", "US-TX", "declined", "email", level="carrier_to_agency")
    guide = w("carrier-A", "US-TX", "target", "guide")
    m = resolve_multistate([cs("carrier-A", "US-TX", email, guide)], "request")
    assert {"axis": "fact", "winner": "email", "loser": "guide", "reason": "authority"} in [
        dict(c) for c in m.conflicts
    ]


def test_no_information_is_not_reported_as_a_conflict():
    u = w("carrier-A", "US-TX", "unknown", "u", level="carrier_to_agency")
    m = resolve_multistate(
        [cs("carrier-A", "US-TX", u, w("carrier-A", "US-TX", sid="guide"))], "request"
    )
    assert m.conflicts == ()


# --- gaps and notices roll up -------------------------------------------------------------------


def test_gaps_roll_up_with_their_state_and_carrier():
    g = Gap("no_appetite_established", key("carrier-A", "US-WY"))
    m = resolve_multistate([cs("carrier-A", "US-WY", gap=g)], "request")
    assert m.gaps == (g,)


def test_notices_roll_up_once_per_rule():
    k = key("carrier-A", "US-TX")
    rule = SopRule(
        "c1", "compliance_rule", "warn", carrier_id=None, effective_from=date(2026, 1, 1)
    )
    ctx = SopContext(date(2026, 12, 7), 18)
    states = []
    for j in ("US-TX", "US-OK"):
        kk = key("carrier-A", j)
        fact = resolve_fact(kk, [])
        states.append(
            CarrierState("carrier-A", j, fact, apply_sop(fact, kk, [rule], ctx), HELD, FIT, None)
        )
    m = resolve_multistate(states, "request")
    assert [(n.code, n.rule_id) for n in m.notices] == [("compliance_warning", "c1")]
    del k


# --- which states, and why ----------------------------------------------------------------------


def test_a_request_with_states_uses_them_and_says_so():
    assert choose_jurisdictions(("US-TX", "US-OK"), ("US-CA",)) == (("US-TX", "US-OK"), "request")


def test_an_empty_request_uses_the_licensed_set_and_says_so():
    assert choose_jurisdictions((), ("US-OK", "US-CA")) == (
        ("US-CA", "US-OK"),
        "tenant_licensed_set",
    )


def test_nothing_requested_and_nothing_licensed_is_empty_not_a_guess():
    assert choose_jurisdictions((), ()) == ((), "tenant_licensed_set")


def test_empty_input_gives_an_empty_output():
    m = resolve_multistate([], "request")
    assert m.results == () and m.intersection == () and m.gaps == () and m.conflicts == ()
    assert m.notices == () and m.states == () and m.matrix == {}
