"""Underwriting fit against the submission profile (ADR 0029). Anything missing is `not_evaluable`
with a reason: never `fits` by default, never `outside` by guess (invariant 17)."""

from collections.abc import Callable, Sequence
from decimal import Decimal

from core.models.resolution import Bands, Fit, Predicate, Profile

# VERIFY: band ends are inclusive. Ambiguity shows more, never less: a false no is the costly error.
_OPS: dict[str, Callable[[Decimal, Decimal], bool]] = {
    "lt": lambda x, v: x < v,
    "lte": lambda x, v: x <= v,
    "gt": lambda x, v: x > v,
    "gte": lambda x, v: x >= v,
    "eq": lambda x, v: x == v,
}
# VERIFY: bands and profile amounts are USD; any other unit is not_evaluable (docs/verify.md).
_UNITS = (None, "USD")


def _checks(bands: Bands, preds: Sequence[Predicate]) -> list[tuple[Predicate, str]]:
    out: list[tuple[Predicate, str]] = []
    for kind, lo, hi in (
        ("revenue", bands.revenue_min, bands.revenue_max),
        ("tiv", bands.tiv_min, bands.tiv_max),
    ):
        if lo is not None:
            out.append((Predicate(kind, "gte", lo, None), f"{kind}_below_min"))
        if hi is not None:
            out.append((Predicate(kind, "lte", hi, None), f"{kind}_above_max"))
    return out + [(p, f"{p.kind}_{p.operator}") for p in preds]


def underwriting_fit(profile: Profile | None, bands: Bands, predicates: Sequence[Predicate]) -> Fit:
    if profile is None:
        return Fit("not_evaluable", ("no_profile",))
    checks = _checks(bands, predicates)
    if not checks:
        return Fit("not_evaluable", ("no_bands",))
    outside: list[str] = []
    unknown: list[str] = []
    for p, reason in checks:
        value = profile.facts.get(p.kind)
        if p.operator not in _OPS or p.units not in _UNITS:
            unknown.append(f"unsupported_predicate:{p.kind}")
        elif value is None:
            unknown.append(f"profile_missing:{p.kind}")
        elif not _OPS[p.operator](value, p.value):
            outside.append(reason)
    if outside:
        return Fit("outside", tuple(outside + unknown))
    return Fit("not_evaluable", tuple(unknown)) if unknown else Fit("fits", ())
