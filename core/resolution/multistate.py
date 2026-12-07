"""Multi-state (docs/07): a per-state answer, never a merged one; the carrier-by-state matrix; the
intersection first. Where two states disagree, the disagreement is the answer. Pure."""

from collections.abc import Sequence

from core.models.resolution import CarrierState, FactVerdict, Gap, MultiState, Notice

_LABEL = {
    "target": "writes", "acceptable": "writes", "active": "writes",
    "restricted": "restricted", "declined": "declines", "withdrawn": "declines",
}  # fmt: skip
_WRITES = (
    "writes",
    "restricted",
)  # a carrier that writes with conditions is still a carrier that writes


def fact_label(fact: FactVerdict) -> str:
    """The word for one fact verdict. A value with no entry (not_filed) is shown as itself."""
    if fact.winner is None or fact.state in ("not_applicable", "not_written"):
        return fact.state
    label = _LABEL.get(fact.winner.value, fact.winner.value)
    # a guide that names no states: the word is not a state's answer, so it is never in `_WRITES`
    return label + "_unconfirmed" if fact.jurisdiction_status == "not_established" else label


def choose_jurisdictions(
    requested: Sequence[str], licensed: Sequence[str]
) -> tuple[tuple[str, ...], str]:
    """Which states, and why. States are never inferred from text; nothing requested and nothing
    licensed is an empty answer, not a guess."""
    if requested:
        return tuple(requested), "request"
    return tuple(sorted(set(licensed))), "tenant_licensed_set"


def _conflicts(s: CarrierState) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    win = s.fact.winner
    if win is not None:
        for lo in s.fact.losers:
            if lo.reason != "no_information":  # no information is not a disagreement
                out.append(
                    {
                        "axis": "fact",
                        "winner": win.statement_id,
                        "loser": lo.statement.statement_id,
                        "reason": lo.reason,
                    }
                )
        if s.recommendation.verdict == "do_not_submit" and fact_label(s.fact) in _WRITES:
            out += [
                {
                    "axis": "recommendation",
                    "winner": r,
                    "loser": win.statement_id,
                    "reason": "sop_overrides_recommendation",
                }
                for r in s.recommendation.rules
            ]
    return out


def _notices(results: Sequence[CarrierState]) -> tuple[Notice, ...]:
    seen: dict[tuple[str, str], Notice] = {}
    for s in results:
        for n in s.recommendation.notices:
            seen.setdefault((n.code, n.rule_id), n)
    return tuple(seen.values())


# VERIFY: the intersection is by the fact axis only; an SOP block or placement gap sits beside it (docs/verify.md).
def resolve_multistate(states: Sequence[CarrierState], basis: str) -> MultiState:
    results = tuple(sorted(states, key=lambda s: (s.carrier_id, s.jurisdiction)))
    juris = tuple(sorted({s.jurisdiction for s in results}))
    matrix: dict[str, dict[str, str]] = {}
    for s in results:
        matrix.setdefault(s.carrier_id, {})[s.jurisdiction] = fact_label(s.fact)
    writes = {c: tuple(j for j in juris if row.get(j) in _WRITES) for c, row in matrix.items()}
    unconfirmed = {
        c: tuple(j for j in juris if row.get(j, "").endswith("_unconfirmed"))
        for c, row in matrix.items()
    }
    inter = tuple(c for c, w in writes.items() if juris and w == juris)
    rest = tuple(c for c in matrix if c not in inter)
    gaps: tuple[Gap, ...] = tuple(g for s in results if (g := s.gap) is not None)
    conflicts = tuple(c for s in results for c in _conflicts(s))
    return MultiState(
        results,
        matrix,
        writes,
        {c: u for c, u in unconfirmed.items() if u},
        juris,
        inter,
        inter + rest,
        gaps,
        conflicts,
        _notices(results),
        basis,
    )
