"""PROTOTYPE (combined reading trial, plan 2026-12-13): the places a model pointed at, kept only as far as
the page and the reference table support them. Pure: no IO, no model.

The model chose which runs are the evidence and what effect they state (ruling R1 pending). Code checks:
- every name it returned is printed in the evidence: a two-letter code exactly as a code ("IN", not
  "in"), a full name as a whole phrase in any case, or the other form of the same jurisdiction
  ("AK" where "Alaska" is printed), through the reference table;
- a name becomes a jurisdiction code only through the reference table; a printed name that is no
  jurisdiction ("Gulf Coast") is reported and never guessed (invariant 2);
- a smaller area ("Long Island") must be printed too, and never widens to its whole state (R7);
- "all" is the fifty states; whether the District of Columbia is in it is left open (R8)."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from core.enrichment.reference import Reference
from core.parsing.structure_types import Place, Reject, Runs

DC_OPEN = "District of Columbia not decided (ruling R8)"


@dataclass(frozen=True)
class VerifiedPlace:
    codes: tuple[str, ...]
    effect: str  # applies | excluded | restricted | refer
    scope: str  # listed | all | all_except_listed
    partial: str | None  # only this part of the coded state(s) is meant
    evidence: str  # the page's own words
    governs: Runs
    unresolved: tuple[str, ...] = ()  # printed names that are no jurisdiction
    note: str | None = None


def _printed(name: str, evidence: str) -> bool:
    name = name.strip()
    if re.fullmatch(r"[A-Z]{2}", name):
        return re.search(rf"(?<![A-Za-z]){name}(?![A-Za-z])", evidence) is not None
    words = r"\s+".join(re.escape(w) for w in name.split())
    return (
        bool(words) and re.search(rf"(?<![A-Za-z]){words}(?![A-Za-z])", evidence, re.I) is not None
    )


def _shown(name: str, evidence: str, ref: Reference, country: str) -> bool:
    """Printed as given, or as the other form of the same jurisdiction in the reference table."""
    if _printed(name, evidence):
        return True
    code = _code(name, ref, country)
    jur = next((j for j in ref.jurisdictions if j.code == code), None)
    return jur is not None and (
        _printed(jur.name, evidence) or _printed(jur.code.split("-")[1], evidence)
    )


def _code(name: str, ref: Reference, country: str) -> str | None:
    name = name.strip()
    for j in ref.jurisdictions:
        if j.country != country:
            continue
        if j.name.lower() == name.lower() or (
            re.fullmatch(r"[A-Z]{2}", name) and j.code == f"{country}-{name}"
        ):
            return j.code
    return None


def _states(ref: Reference, country: str) -> list[str]:
    kind = "state" if country == "US" else "province"
    return sorted(j.code for j in ref.jurisdictions if j.country == country and j.kind == kind)


def _one(p: Place, evidence: str, ref: Reference, country: str) -> VerifiedPlace | Reject:
    missing = [n for n in p.names if not _shown(n, evidence, ref, country)]
    if missing:
        return Reject("place", f"name not printed in the evidence: {', '.join(missing)}")
    if p.partial and not _printed(p.partial, evidence):
        return Reject("place", f"partial area not printed in the evidence: {p.partial}")
    found = {n: _code(n, ref, country) for n in p.names}
    listed = sorted({c for c in found.values() if c})
    unresolved = tuple(n for n, c in found.items() if c is None)
    if p.scope == "all":
        codes, note = _states(ref, country), DC_OPEN if country == "US" else None
    elif p.scope == "all_except_listed":
        codes, note = [c for c in _states(ref, country) if c not in listed], None
    else:
        codes, note = listed, None
    if not codes:
        return Reject("place", "no jurisdiction named")
    return VerifiedPlace(
        tuple(codes), p.effect, p.scope, p.partial, evidence, p.governs, unresolved, note
    )


def places_for(
    places: Sequence[Place], text_of: Callable[[Runs], str], ref: Reference, country: str = "US"
) -> tuple[list[VerifiedPlace], list[Reject]]:
    """Each place checked against its own evidence words (`text_of` gives the page's words for runs)."""
    kept: list[VerifiedPlace] = []
    rejected: list[Reject] = []
    for p in places:
        got = _one(p, text_of(p.evidence), ref, country)
        (rejected if isinstance(got, Reject) else kept).append(got)  # type: ignore[arg-type]
    return kept, rejected
