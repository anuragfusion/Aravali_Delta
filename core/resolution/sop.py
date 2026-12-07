"""SOP rules by kind (docs/00-domain.md, docs/07). An SOP overrides the RECOMMENDATION, never the fact.
Every rule that applies is cited; commission and compliance rules are always displayed; a stale
override is flagged. Pure: the rules arrive by exact SQL, never from retrieval."""

import calendar
from collections.abc import Sequence
from datetime import date

from core.models.resolution import (
    FactVerdict,
    Notice,
    Recommendation,
    SopContext,
    SopRule,
    SubjectKey,
)

# Kinds that move the recommendation. The others only add notices or context.
_DECIDING = ("carrier_preference", "class_restriction", "commission_rule")
_BLOCK, _PREFER = "do_not_submit", "prefer"


def _months_back(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def _applies(r: SopRule, key: SubjectKey, ctx: SopContext) -> bool:
    if r.superseded_by is not None:
        return False
    if (r.effective_from and r.effective_from > ctx.today) or (
        r.effective_to and r.effective_to < ctx.today
    ):
        return False
    unit_ok = r.business_unit_id is None or ctx.business_unit_id in (None, r.business_unit_id)
    return (
        unit_ok
        and r.carrier_id in (None, key.carrier_id)
        and (not r.lob_codes or key.lob_code in r.lob_codes)
        and (not r.jurisdictions or key.jurisdiction in r.jurisdictions)
    )


def _unverified(r: SopRule) -> bool:
    """A class restriction names classes. No class-code mapping exists (ADR 0029), so it cannot be
    matched to a class label: it is cited, never asserted either way."""
    return r.sop_kind == "class_restriction" or bool(r.class_codes)


# VERIFY: `require` is read as `prefer`; `priority` is not used to break a conflict (docs/verify.md).
def _vote(r: SopRule) -> str | None:
    if _unverified(r):
        return "unresolved"
    return {"prohibit": _BLOCK, "prefer": _PREFER, "require": _PREFER}.get(r.directive)


def _verdict(votes: set[str]) -> str:
    if not votes:
        return "no_rule"
    return (
        votes.pop() if len(votes) == 1 else "unresolved"
    )  # a prohibition and a preference: both cited


# VERIFY: stale = older than N months AND the carrier's statement is newer, or review_by passed (docs/verify.md).
def _stale(r: SopRule, fact: FactVerdict, ctx: SopContext) -> dict[str, object] | None:
    carrier = fact.winner.effective_date if fact.winner else None
    old = r.effective_from is not None and r.effective_from < _months_back(
        ctx.today, ctx.stale_months
    )
    why = None
    if old and carrier is not None and r.effective_from is not None and carrier > r.effective_from:
        why = "older_than_carrier_statement"
    elif r.review_by is not None and r.review_by < ctx.today:
        why = "review_date_passed"
    if why is None:
        return None
    return {
        "reason": why,
        "effective_from": str(r.effective_from),
        "date_inferred": r.effective_date_is_inferred,
    }


def _notices(
    rules: Sequence[SopRule], deciding: Sequence[SopRule], fact: FactVerdict, ctx: SopContext
) -> tuple[Notice, ...]:
    out: list[Notice] = []
    for r in rules:
        # Disclosure is not optional: a flag that can switch it off will be switched off.
        if r.sop_kind == "commission_rule" or r.requires_disclosure:
            out.append(Notice("commission_disclosure", True, r.rule_id, {}))
        if r.sop_kind == "compliance_rule":
            out.append(Notice("compliance_warning", True, r.rule_id, {}))
        if r.sop_kind == "binding_rule":
            out.append(Notice("binding_warning", True, r.rule_id, {}))
        if r.sop_kind == "submission_workflow":
            out.append(Notice("submission_checklist", True, r.rule_id, {}))
    for r in deciding:
        if not _unverified(r) and (params := _stale(r, fact, ctx)) is not None:
            out.append(Notice("sop_stale", True, r.rule_id, params))
    return tuple({(n.code, n.rule_id): n for n in reversed(out)}.values())[::-1]


def apply_sop(
    fact: FactVerdict, key: SubjectKey, rules: Sequence[SopRule], ctx: SopContext
) -> Recommendation:
    mine = [r for r in rules if _applies(r, key, ctx)]
    deciding = [r for r in mine if r.sop_kind in _DECIDING and _vote(r) is not None]
    verdict = _verdict({v for r in deciding if (v := _vote(r))})
    why = "; ".join(r.reason or r.rule_text or r.rule_id for r in deciding)
    if verdict == "unresolved":
        why = f"a rule may apply and cannot be matched or reconciled: {why}"
    return Recommendation(
        verdict,
        tuple(r.rule_id for r in deciding),
        why,
        _notices(mine, deciding, fact, ctx),
        tuple(r.rule_id for r in mine if r.sop_kind == "service_standard"),
    )
