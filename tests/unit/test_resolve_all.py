"""core/resolve.py composes the five resolvers over a Bundle: every carrier x state x line, nothing
dropped for lack of data, nothing invented. Pure: the bundle is built by hand with fictitious ids."""

from dataclasses import replace
from datetime import date

from core.models.resolution import (
    Appointment,
    Bundle,
    ChunkScope,
    Discovery,
    Licence,
    SopContext,
    SopRule,
)
from core.resolve import resolve_all
from tests.unit.resolution_builders import st

TODAY = date(2026, 12, 7)
CTX = SopContext(today=TODAY, stale_months=18)


def bundle(  # noqa: PLR0913
    stmts=(), *, juris=("US-TX",), rules=(), lics=(), apps=(), chunks=()
):
    return Bundle(
        tuple(juris), "request", tuple(stmts), tuple(rules), tuple(lics), tuple(apps), tuple(chunks)
    )


def run(b, *, carriers=("carrier-A",), lobs=("GL",), label="roofing"):
    return resolve_all(b, carriers, lobs, label, CTX)


def only(res, lob="GL"):
    return res.by_lob[lob]


def test_no_class_label_skips_resolution_and_says_why():
    res = run(bundle([st()]), label=None)
    assert (res.by_lob, res.skipped) == ({}, "no_class_label")


def test_one_statement_resolves_to_a_per_state_answer():
    ms = only(run(bundle([st("s1", "target")])))
    assert ms.matrix == {"carrier-A": {"US-TX": "writes"}}
    assert ms.results[0].fact.winner.statement_id == "s1"


def test_placement_and_fit_are_filled_from_what_exists_and_say_so_when_not():
    r = only(run(bundle([st()]))).results[0]
    assert (r.placement.licence, r.placement.appointment) == ("not_recorded", "not_recorded")
    assert (r.fit.status, r.fit.reasons) == ("not_evaluable", ("no_profile",))


def test_licence_and_appointment_reach_the_right_carrier_and_state():
    lic = Licence("US-TX", ("GL",), False, date(2020, 1, 1), None)
    app = Appointment("carrier-A", "US-TX", "direct", date(2020, 1, 1), None)
    r = only(run(bundle([st()], lics=[lic], apps=[app]))).results[0]
    assert (r.placement.licence, r.placement.appointment, r.placement.loa) == ("held",) * 3


def test_a_carrier_with_no_statement_is_still_in_the_answer_with_a_gap():
    ms = only(
        run(
            bundle(
                [],
            ),
            carriers=("carrier-A", "carrier-B"),
        )
    )
    assert set(ms.matrix) == {"carrier-A", "carrier-B"}
    assert {g.code for g in ms.gaps} == {"no_appetite_established"}
    assert {r.fact.state for r in ms.results} == {"not_established"}


def test_every_state_is_answered_separately():
    stmts = [st("tx", "target"), st("ok", "declined", jurisdiction="US-OK")]
    ms = only(run(bundle(stmts, juris=("US-TX", "US-OK"))))
    assert ms.matrix["carrier-A"] == {"US-OK": "declines", "US-TX": "writes"}


def test_a_chunk_covering_the_line_hides_the_gap_only_for_that_carrier():
    chunk = ChunkScope("c1", "national", (), "carrier-A", ("GL",), "carrier_published")
    ms = only(run(bundle([], chunks=[chunk]), carriers=("carrier-A", "carrier-B")))
    assert [g.key.carrier_id for g in ms.gaps] == ["carrier-B"]


def test_an_sop_prohibition_changes_the_recommendation_not_the_fact():
    rule = SopRule("r1", "carrier_preference", "prohibit", carrier_id="carrier-A",
                   effective_from=date(2026, 1, 1), reason="agency policy")  # fmt: skip
    r = only(run(bundle([st()], rules=[rule]))).results[0]
    assert (r.fact.state, r.recommendation.verdict) == ("decided", "do_not_submit")


def test_each_line_is_resolved_on_its_own_statements():
    stmts = [st("gl", "target", lob="GL"), st("wc", "declined", lob="WC")]
    res = run(bundle(stmts), lobs=("GL", "WC"))
    assert set(res.by_lob) == {"GL", "WC"}
    assert only(res, "GL").matrix["carrier-A"]["US-TX"] == "writes"
    assert only(res, "WC").matrix["carrier-A"]["US-TX"] == "declines"


def test_a_missing_line_is_taken_from_the_lines_of_the_matching_rows():
    stmts = [
        st("wc", "declined", lob="WC"),
        st("gl", "target", lob="GL"),
        st("any", "target", lob=None),
    ]
    res = run(bundle(stmts), lobs=())
    assert list(res.by_lob) == ["GL", "WC"]  # sorted, a row with no line names none


def test_a_missing_line_with_no_rows_is_a_gap_per_carrier_and_state_not_a_skip():
    # the question WAS asked (carrier and class are known) and nothing answered it: that is a gap, and
    # `skipped` would read as "we could not ask" (owner ruling 2026-12-07)
    res = run(bundle([], juris=("US-TX", "US-OK")), lobs=(), carriers=("carrier-A",))
    assert (res.by_lob, res.skipped) == ({}, None)
    assert sorted((g.code, g.key.jurisdiction, g.key.lob_code) for g in res.gaps) == [
        ("no_appetite_established", "US-OK", None),
        ("no_appetite_established", "US-TX", None),
    ]


def test_a_carrier_with_matching_evidence_never_vanishes_even_when_no_verdict_can_be_made():
    # docs/07: a carrier with any matching evidence cannot disappear from the response. No line, no row,
    # but a chunk covers it here: scope_unresolved, citing that chunk (owner ruling 2026-12-07)
    chunk = ChunkScope("c1", "national", (), "carrier-A", ("GL",), "carrier_published")
    (g,) = run(bundle([], chunks=[chunk]), lobs=()).gaps
    assert (g.code, g.key.carrier_id, g.evidence) == ("scope_unresolved", "carrier-A", ("c1",))


def test_another_carriers_chunk_or_an_sop_chunk_hides_nothing():
    other = ChunkScope("c1", "national", (), "carrier-B", ("GL",), "carrier_published")
    sop = ChunkScope("c2", "national", (), "carrier-A", ("GL",), "agency_sop")
    assert len(run(bundle([], chunks=[other, sop]), lobs=()).gaps) == 1


def test_nothing_named_and_nothing_found_is_skipped_for_want_of_a_carrier():
    # "found": discovery ran (2026-12-08: the bundle now says so; an empty list alone never did)
    res = run(replace(bundle([]), discovery=Discovery.RAN_AND_EMPTY), carriers=(), lobs=())
    assert (res.by_lob, res.gaps, res.skipped) == ({}, (), "no_carriers")


def test_the_answer_does_not_depend_on_the_input_order():
    stmts = [
        st("a", "target"),
        st("b", "declined", on=date(2025, 1, 1)),
        st("c", "acceptable", jurisdiction="US-OK"),
    ]
    b = bundle(stmts, juris=("US-TX", "US-OK"))
    assert run(b) == run(replace(b, statements=tuple(reversed(stmts))))


def test_nothing_is_truncated_by_the_resolver_itself():
    assert run(bundle([st()])).truncated is None


def test_the_asked_class_matches_the_stored_one_whatever_its_case_and_spacing():
    # statements carry the label as the store normalises it; the request is the caller's own spelling
    ms = only(
        run(
            bundle([st("s1", "target", class_label="roofing contractors")]),
            label="  Roofing   CONTRACTORS ",
        )
    )
    assert ms.matrix == {"carrier-A": {"US-TX": "writes"}}


def test_a_plain_no_evidence_gap_cites_nothing():
    (g,) = run(bundle([]), lobs=()).gaps
    assert (g.code, g.evidence) == ("no_appetite_established", ())


def test_no_state_asked_and_none_licensed_says_no_licensed_jurisdictions_never_silence():
    """Owner ruling 2026-12-08 (dev probe): no state in the request and an agency with no licensed
    state resolved to no line, no result and no gap. Not a coverage gap either: that would say the
    carrier's guide is silent, when the fault is the agency's configuration. Its own outcome."""
    b = replace(bundle([st()], juris=()), basis="tenant_licensed_set")
    res = run(b)
    assert (res.by_lob, res.gaps, res.skipped) == ({}, (), "no_licensed_jurisdictions")


def test_a_licensed_set_with_states_is_resolved_as_before():
    b = replace(bundle([st()], juris=("US-TX",)), basis="tenant_licensed_set")
    res = run(b)
    assert res.skipped is None and only(res).results


def test_no_carriers_is_said_only_when_discovery_ran_and_found_none():
    """Owner ruling 2026-12-08, the invariant, not the order of checks: an empty carrier list is not
    evidence that discovery looked. A bundle that never says discovery ran (the default) cannot be
    answered `no_carriers`; one that did not run says why."""
    ran = replace(bundle([]), discovery=Discovery.RAN_AND_EMPTY)
    assert run(ran, carriers=(), lobs=()).skipped == "no_carriers"
    never = replace(bundle([]), discovery=Discovery.DID_NOT_RUN, discovery_reason="no_class_label")
    assert run(never, carriers=(), lobs=()).skipped == "no_class_label"
    for d in (Discovery.DID_NOT_RUN, Discovery.NAMED, Discovery.RAN_AND_FOUND):
        res = run(replace(bundle([]), discovery=d), carriers=(), lobs=())
        assert res.skipped != "no_carriers", d


def test_no_carrier_no_state_and_none_licensed_is_no_licensed_jurisdictions_not_no_carriers():
    """Discovery needs states: with none asked and none licensed it never ran. Dev probe row 22 (no
    carrier, no state) was counted a correct abstention on `no_carriers` while nothing was looked at."""
    b = replace(bundle([], juris=()), basis="tenant_licensed_set",
                discovery=Discovery.DID_NOT_RUN, discovery_reason="no_licensed_jurisdictions")  # fmt: skip
    assert run(b, carriers=(), lobs=()).skipped == "no_licensed_jurisdictions"
