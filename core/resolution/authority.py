"""Fact axis: carrier-to-agency beats carrier-published before anything else, and recency does not
cross the level (docs/07). agency_sop never appears here (invariant 19)."""

from collections.abc import Sequence
from dataclasses import replace

from core.models.ingest import AUTHORITY_RANK
from core.models.resolution import FactVerdict, Loser, Statement, SubjectKey
from core.resolution.conditions import (
    fact_conditions,
    fact_disclaimers,
    fact_unresolved,
    is_partial,
    unconfirmed_reason,
)
from core.resolution.jurisdiction import (
    NOT_APPLICABLE,
    NOT_WRITTEN,
    applies,
    carve_outs,
    decide_within_level,
    decline_exceptions,
    unqualified,
)

FACT_LEVELS = ("carrier_to_agency", "carrier_published")


def resolve_fact(key: SubjectKey, stmts: Sequence[Statement]) -> FactVerdict:
    for s in stmts:
        if s.authority_type not in FACT_LEVELS:
            raise ValueError(
                f"{s.authority_type!r} is not a fact-axis level: agency_sop never appears here"
            )
    whole = [s for s in stmts if applies(s, key) and not is_partial(s)]
    v = _decide(stmts, whole + carve_outs(stmts, key))
    status: str | None = "confirmed" if v.state != "not_established" else None
    reason: str | None = None
    if (
        status is None
    ):  # nothing confirmed speaks for it: a guide naming no states, or part of a state
        v, status, reason = _unconfirmed(stmts, key)
    said = (v.winner, *v.agreeing) if v.winner else ()
    return replace(
        v, context=decline_exceptions(stmts, key), jurisdiction_status=status,
        jurisdiction_reason=reason, conditions=fact_conditions(said),
        disclaimers=fact_disclaimers(said), unresolved_notes=fact_unresolved(said),
    )  # fmt: skip


def _unconfirmed(
    stmts: Sequence[Statement], key: SubjectKey
) -> tuple[FactVerdict, str | None, str | None]:
    part = [s for s in stmts if applies(s, key) and is_partial(s)]
    v = _decide(stmts, unqualified(stmts, key) + part)
    if v.state == "not_established":
        return v, None, None
    return v, "not_established", unconfirmed_reason((v.winner, *v.tied) if v.winner else v.tied)


def _decide(stmts: Sequence[Statement], mine: list[Statement]) -> FactVerdict:
    # an "unknown" is no information, never an override (invariant 17)
    blank = tuple(Loser(s, "no_information") for s in mine if s.value == "unknown")
    stated = [s for s in mine if s.value != "unknown"]
    if not stated:
        return FactVerdict("not_established", None, blank, ())
    top = max(AUTHORITY_RANK[s.authority_type] for s in stated)
    here = [s for s in stated if AUTHORITY_RANK[s.authority_type] == top]
    lower = tuple(Loser(s, "authority") for s in stated if s not in here)
    r = decide_within_level(here)
    losers = r.losers + lower + blank
    if r.winner is None:
        return FactVerdict("unresolved", None, losers, r.tied, r.flags)
    state = {NOT_APPLICABLE: "not_applicable", NOT_WRITTEN: "not_written"}.get(
        r.winner.value, "decided"
    )
    return FactVerdict(state, r.winner, losers, (), r.flags, agreeing=r.agreeing)
