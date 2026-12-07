"""Fact axis: carrier-to-agency beats carrier-published before anything else, and recency does not
cross the level (docs/07). agency_sop never appears here (invariant 19)."""

from collections.abc import Sequence

from core.models.ingest import AUTHORITY_RANK
from core.models.resolution import FactVerdict, Loser, Statement, SubjectKey
from core.resolution.jurisdiction import NOT_APPLICABLE, applies, decide_within_level

FACT_LEVELS = ("carrier_to_agency", "carrier_published")


def resolve_fact(key: SubjectKey, stmts: Sequence[Statement]) -> FactVerdict:
    for s in stmts:
        if s.authority_type not in FACT_LEVELS:
            raise ValueError(
                f"{s.authority_type!r} is not a fact-axis level: agency_sop never appears here"
            )
    mine = [s for s in stmts if applies(s, key)]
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
    state = "not_applicable" if r.winner.value == NOT_APPLICABLE else "decided"
    return FactVerdict(state, r.winner, losers, (), r.flags)
