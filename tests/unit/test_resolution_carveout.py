"""A state carve-out is a statement about the excluded state (ADR 0029 item 18): "all states except TX"
says TX is not written, citing the row, even when the included states could not be counted. A decline
with an exception ("declined everywhere but TX") says nothing about TX: the exception is OUT of the
decline, not a refusal, and "not written" would be a false no."""

from datetime import date

from core.resolution.authority import resolve_fact
from core.resolution.gaps import find_gap
from core.resolution.multistate import fact_label
from tests.unit.resolution_builders import KEY, st

EXCEPT_TX = ("US-TX",)


def blocked(sid="row", value="target", **kw):
    # "all states except TX", states not filled in: blocked_on_reference, so no state of its own
    return st(sid, value, coverage="unresolved", jurisdiction=None, excluded=EXCEPT_TX, **kw)


def expanded(sid, juris, value="target", **kw):
    return st(sid, value, jurisdiction=juris, excluded=EXCEPT_TX, **kw)


def test_the_excluded_state_is_not_written_and_cites_the_row():
    v = resolve_fact(KEY, [blocked("the-row")])
    assert (v.state, v.winner.statement_id) == ("not_written", "the-row")
    assert fact_label(v) == "not_written"


def test_it_holds_when_the_included_states_were_never_counted():
    # blocked_on_reference: we cannot list who IS written, but who is excluded BY NAME is certain
    assert resolve_fact(KEY, [blocked()]).state == "not_written"


def test_a_state_that_is_not_excluded_gets_no_such_verdict():
    ok = KEY.__class__(KEY.carrier_id, "US-OK", KEY.lob_code, KEY.class_label)
    v = resolve_fact(ok, [blocked()])
    assert (v.state, v.winner) == ("not_established", None)
    assert (
        find_gap(ok, [blocked()], []).code == "scope_unresolved"
    )  # the included states stay unknown


def test_expanded_rows_naming_the_same_exclusion_do_not_make_a_tie():
    rows = [expanded("a", "US-OK"), expanded("b", "US-CA"), expanded("c", "US-WA")]
    v = resolve_fact(KEY, rows)
    assert v.state == "not_written"  # one carve-out, not three statements fighting each other


def test_a_carve_out_is_an_answer_and_never_a_gap():
    assert find_gap(KEY, [blocked()], []) is None


def test_a_decline_with_an_exception_says_nothing_about_the_excepted_state():
    # "declined in all states except TX": TX is outside the decline. Calling it "not written" is a false no.
    v = resolve_fact(KEY, [blocked(value="declined")])
    assert (v.state, v.winner) == ("not_established", None)


def test_unknown_and_not_applicable_carve_outs_say_nothing_either():
    assert resolve_fact(KEY, [blocked(value="unknown")]).state == "not_established"
    assert resolve_fact(KEY, [blocked(value="not_applicable")]).state == "not_established"


def test_all_three_positive_appetites_carve_out():
    for value in ("target", "acceptable", "restricted"):
        assert resolve_fact(KEY, [blocked(value=value)]).state == "not_written"


def test_a_statement_naming_the_state_beats_the_carve_out_on_specificity():
    explicit = st("explicit", "target")  # a Texas row of its own
    v = resolve_fact(KEY, [blocked("carve"), explicit])
    assert (v.state, v.winner.statement_id) == ("decided", "explicit")
    assert [(x.statement.statement_id, x.reason) for x in v.losers] == [("carve", "specificity")]


def test_a_newer_carve_out_against_an_older_explicit_row_is_unresolved():
    old = st("explicit", "target", on=date(2024, 1, 1))
    new = blocked("carve", on=date(2026, 6, 1))
    # recency and specificity disagree: unresolved, both returned (docs/07, until verify.md settles it)
    v = resolve_fact(KEY, [old, new])
    assert v.state == "unresolved"


def test_a_level2_statement_beats_a_published_carve_out():
    email = st("email", "target", level="carrier_to_agency")
    v = resolve_fact(KEY, [blocked("carve"), email])
    assert (v.state, v.winner.statement_id) == ("decided", "email")


def test_another_carrier_line_or_class_does_not_carve_out():
    for kw in ({"carrier": "carrier-B"}, {"lob": "WC"}, {"class_label": "plumbing"}):
        assert resolve_fact(KEY, [blocked(**kw)]).state == "not_established"


def test_a_statement_with_no_exclusions_is_unchanged():
    assert resolve_fact(KEY, [st("plain", "target")]).state == "decided"
