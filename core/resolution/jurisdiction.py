"""The ordered list of docs/07-resolution.md, within one authority level: recency, specificity,
restrictiveness, confidence, otherwise unresolved. A tie is never broken."""

from collections.abc import Sequence
from typing import Final

from core.models.resolution import Comparison, LevelResult, Loser, Statement, SubjectKey

# VERIFY: owner ruling 2026-12-07, a domain assumption and not a derivation (docs/verify.md).
# Jurisdiction > class > LOB > program, compared in this order. A program says which product, not how
# exact the answer is, so it is last. This is the one place that order lives.
SPECIFICITY_ORDER: Final = ("jurisdiction", "class", "lob", "program")

_APPETITE: Final = ("target", "acceptable", "restricted", "declined")
_STATUS: Final = ("active", "restricted", "withdrawn")  # not_filed and unknown have no position
_SCALE: Final = {"appetite": _APPETITE, "status": _STATUS}
_PRECISION: Final = {"year": 1, "month": 2, "day": 3}
NOT_APPLICABLE: Final = "not_applicable"


def applies(s: Statement, key: SubjectKey) -> bool:
    """Applicability is pure code: carrier, jurisdiction coverage, LOB and class (docs/07)."""
    if s.carrier_id != key.carrier_id:
        return False
    if s.coverage == "state":
        covered = s.jurisdiction == key.jurisdiction
    else:
        covered = s.coverage == "national"  # unresolved never applies (invariant 2)
    return (
        covered
        and s.lob_code in (None, key.lob_code)
        and (s.class_label is None or s.class_label == key.class_label)
    )


def _recency(a: Statement, b: Statement) -> str:
    if a.effective_date is None or b.effective_date is None:
        if a.effective_date is b.effective_date:
            return "tie"
        return "b" if a.effective_date is None else "a"  # a missing date is not recent
    n = min(_PRECISION[a.date_precision], _PRECISION[b.date_precision])
    ka = (a.effective_date.year, a.effective_date.month, a.effective_date.day)[:n]
    kb = (b.effective_date.year, b.effective_date.month, b.effective_date.day)[:n]
    if ka != kb:
        return "a" if ka > kb else "b"
    if a.date_is_inferred != b.date_is_inferred:  # an inferred date loses only on equal dates
        return "b" if a.date_is_inferred else "a"
    return "tie"


def _specificity(s: Statement) -> tuple[bool, ...]:
    has = {
        "jurisdiction": s.coverage == "state",
        "class": s.class_label is not None,
        "lob": s.lob_code is not None,
        "program": s.program is not None,
    }
    return tuple(has[d] for d in SPECIFICITY_ORDER)


def _ordered(ka: object, kb: object) -> str:
    if ka == kb:
        return "tie"
    return "a" if ka > kb else "b"  # type: ignore[operator]


def _position(s: Statement) -> tuple[int, int] | None:
    scale = _SCALE[s.axis]
    if s.value not in scale:
        return None
    return scale.index(s.value), 0 if s.hedged else 1  # hedged is less restrictive


def _restrictiveness(a: Statement, b: Statement) -> str:
    if NOT_APPLICABLE in (a.value, b.value):
        return "tie"  # off the scale: this step cannot compare it (ADR 0029, 2026-12-07)
    pa, pb = _position(a), _position(b)
    if pa is None or pb is None:
        return "tie" if pa is pb else ("b" if pa is None else "a")  # no position never wins
    return _ordered(pa, pb)


def _confidence(a: Statement, b: Statement) -> str:
    if a.confidence is None or b.confidence is None or a.confidence_method is None:
        return "tie"
    if a.confidence_method != b.confidence_method:
        return "tie"  # not comparable across methods
    return _ordered(a.confidence, b.confidence)


def compare(a: Statement, b: Statement) -> Comparison:
    rec, spec = _recency(a, b), _ordered(_specificity(a), _specificity(b))
    if rec != "tie" and spec != "tie" and rec != spec:
        return Comparison("conflict", "recency")  # until verify.md settles it: both unresolved
    for step, out in (
        ("recency", rec),
        ("specificity", spec),
        ("restrictiveness", _restrictiveness(a, b)),
        ("confidence", _confidence(a, b)),
    ):
        if out != "tie":
            return Comparison(out, step)  # type: ignore[arg-type]
    return Comparison("tie", "")


def _flags(stmts: Sequence[Statement]) -> tuple[str, ...]:
    """Same level, one says not_applicable and another gives an appetite: a data-quality signal,
    flagged even when recency decided."""
    na = any(s.value == NOT_APPLICABLE for s in stmts)
    other = any(s.value != NOT_APPLICABLE and _position(s) is not None for s in stmts)
    return ("applicability_conflict",) if na and other else ()


def decide_within_level(stmts: Sequence[Statement]) -> LevelResult:
    beaten: dict[str, str] = {}
    for s in stmts:
        for o in stmts:
            if o is not s and (c := compare(o, s)).outcome == "a":
                beaten.setdefault(s.statement_id, c.step)
    left = tuple(s for s in stmts if s.statement_id not in beaten)
    losers = tuple(Loser(s, beaten[s.statement_id]) for s in stmts if s.statement_id in beaten)
    flags = _flags(stmts)
    if len(left) == 1:
        return LevelResult(left[0], (), losers, flags)
    return LevelResult(None, left or tuple(stmts), losers, flags)
