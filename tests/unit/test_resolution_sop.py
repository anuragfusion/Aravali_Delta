"""SOP rules by kind (docs/00-domain.md, docs/07): an SOP overrides the RECOMMENDATION, never the fact.
Every rule that applies is cited; a stale override is flagged; commission and compliance rules are
always displayed. Hard rules come from exact SQL, so this module never sees retrieval."""

from datetime import date

from core.resolution.sop import apply_sop

from core.models.resolution import SopContext, SopRule
from core.resolution.authority import resolve_fact
from tests.unit.resolution_builders import KEY, st

TODAY = date(2026, 12, 7)
CTX = SopContext(today=TODAY, stale_months=18)
FACT = resolve_fact(KEY, [st("guide", "target", on=date(2026, 6, 1))])


def rule(rid="r1", kind="carrier_preference", directive="prohibit", **kw) -> SopRule:
    base = {
        "carrier_id": "carrier-A",
        "effective_from": date(2026, 1, 1),
        "reason": "agency policy",
    }
    return SopRule(rule_id=rid, sop_kind=kind, directive=directive, **{**base, **kw})


def rec(*rules, fact=FACT, ctx=CTX):
    return apply_sop(fact, KEY, list(rules), ctx)


def codes(r):
    return {(n.code, n.rule_id, n.must_display) for n in r.notices}


# --- verdicts -----------------------------------------------------------------------------------


def test_no_rule_is_no_rule_and_empty():
    r = rec()
    assert (r.verdict, r.rules, r.notices, r.context) == ("no_rule", (), (), ())


def test_a_prohibition_blocks_a_carrier_the_guide_would_write_and_cites_the_rule_and_reason():
    r = rec(rule())
    assert (r.verdict, r.rules) == ("do_not_submit", ("r1",))
    assert "agency policy" in r.reason  # an unexplained override gets ignored


def test_the_rule_text_explains_when_no_reason_was_given():
    r = rec(rule(reason=None, rule_text="no roofing via this carrier"))
    assert "no roofing via this carrier" in r.reason


def test_a_preference_is_prefer():
    assert rec(rule(directive="prefer")).verdict == "prefer"


def test_a_class_restriction_removes_the_class():
    r = rec(rule(kind="class_restriction", carrier_id=None))
    assert (
        r.verdict == "unresolved"
    )  # see the class_codes test: it names classes we cannot match yet


def test_the_rule_is_independent_of_the_fact_axis():
    nothing = resolve_fact(KEY, [])
    assert rec(rule(), fact=nothing).verdict == "do_not_submit"


# --- which rules apply --------------------------------------------------------------------------


def test_a_rule_for_another_carrier_jurisdiction_or_lob_does_not_apply():
    assert rec(rule(carrier_id="carrier-B")).verdict == "no_rule"
    assert rec(rule(jurisdictions=("US-OK",))).verdict == "no_rule"
    assert rec(rule(lob_codes=("WC",))).verdict == "no_rule"


def test_a_rule_with_no_carrier_or_empty_lists_applies_to_everything():
    assert rec(rule(carrier_id=None, jurisdictions=(), lob_codes=())).verdict == "do_not_submit"
    assert rec(rule(jurisdictions=("US-TX",), lob_codes=("GL",))).verdict == "do_not_submit"


def test_superseded_and_out_of_window_rules_are_ignored():
    assert rec(rule(superseded_by="r2")).verdict == "no_rule"
    assert rec(rule(effective_to=date(2026, 11, 1))).verdict == "no_rule"
    assert rec(rule(effective_from=date(2027, 1, 1))).verdict == "no_rule"
    assert rec(rule(effective_to=TODAY)).verdict == "do_not_submit"  # both ends are valid days


def test_a_business_unit_rule_applies_to_that_unit_only():
    r = rule(kind="binding_rule", directive="warn", business_unit_id="bu-2")
    assert rec(r, ctx=SopContext(TODAY, 18, business_unit_id="bu-1")).notices == ()
    assert codes(rec(r, ctx=SopContext(TODAY, 18, business_unit_id="bu-2"))) == {
        ("binding_warning", "r1", True)
    }
    assert rec(
        rule(kind="binding_rule", directive="warn"), ctx=SopContext(TODAY, 18, "bu-9")
    ).notices


def test_a_rule_naming_class_codes_is_cited_but_never_asserted_against_a_class_label():
    # no class-code mapping exists yet (ADR 0029): a false "do not submit" is the costly error
    r = rec(rule(class_codes=("5551",)))
    assert (r.verdict, r.rules) == ("unresolved", ("r1",))


def test_a_compliance_rule_naming_class_codes_is_still_displayed():
    r = rec(rule(kind="compliance_rule", directive="warn", class_codes=("5551",)))
    assert ("compliance_warning", "r1", True) in codes(r)


# --- conflicts between rules --------------------------------------------------------------------


def test_two_prohibitions_agree_and_both_are_cited():
    r = rec(rule("r1"), rule("r2"))
    assert (r.verdict, set(r.rules)) == ("do_not_submit", {"r1", "r2"})


def test_a_prohibition_and_a_preference_are_unresolved_and_both_cited():
    # nothing says which direction `priority` runs, so it is not used to break the tie (verify.md)
    r = rec(rule("r1"), rule("r2", directive="prefer"))
    assert (r.verdict, set(r.rules)) == ("unresolved", {"r1", "r2"})


# --- notices by kind ----------------------------------------------------------------------------


def test_a_commission_rule_is_always_disclosed_even_if_the_flag_is_false():
    r = rec(rule(kind="commission_rule", directive="prefer", requires_disclosure=False))
    assert ("commission_disclosure", "r1", True) in codes(r)


def test_any_rule_flagged_for_disclosure_is_disclosed():
    r = rec(rule(requires_disclosure=True))
    assert ("commission_disclosure", "r1", True) in codes(r)


def test_a_compliance_rule_is_never_suppressed_by_a_prohibition_or_a_gap():
    r = rec(
        rule("r1"), rule("r2", kind="compliance_rule", directive="warn"), fact=resolve_fact(KEY, [])
    )
    assert ("compliance_warning", "r2", True) in codes(r)


def test_workflow_is_a_checklist_and_service_standard_is_context_only():
    r = rec(
        rule("w", kind="submission_workflow", directive="require"),
        rule("s", kind="service_standard", directive="warn"),
    )
    assert codes(r) == {("submission_checklist", "w", True)}
    assert r.context == ("s",)
    assert r.verdict == "no_rule"  # neither filters nor ranks


# --- a stale override ---------------------------------------------------------------------------


def stale(**kw):
    return codes(rec(rule(**kw)))


def test_an_override_older_than_18_months_over_a_newer_carrier_statement_is_flagged():
    assert ("sop_stale", "r1", True) in stale(effective_from=date(2024, 1, 1))


def test_exactly_18_months_is_not_stale_and_one_day_over_is():
    assert not any(c[0] == "sop_stale" for c in stale(effective_from=date(2025, 6, 7)))
    assert any(c[0] == "sop_stale" for c in stale(effective_from=date(2025, 6, 6)))


def test_a_rule_newer_than_the_carrier_statement_is_not_stale():
    fact = resolve_fact(KEY, [st("guide", "target", on=date(2023, 1, 1))])
    assert not rec(rule(effective_from=date(2024, 1, 1)), fact=fact).notices


def test_a_passed_review_date_is_flagged_even_when_recent():
    assert ("sop_stale", "r1", True) in stale(review_by=date(2026, 11, 1))


def test_the_flag_says_when_the_rule_date_was_inferred():
    r = rec(rule(effective_from=date(2024, 1, 1), effective_date_is_inferred=True))
    (n,) = [n for n in r.notices if n.code == "sop_stale"]
    assert n.params["date_inferred"] is True


def test_a_rule_that_does_not_override_is_never_stale():
    r = rec(rule(kind="service_standard", directive="warn", effective_from=date(2020, 1, 1)))
    assert not r.notices
