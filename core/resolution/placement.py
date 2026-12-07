"""Licence, appointment and line of authority, as three fields (invariant 13, ADR 0029).
A missing record is `not_recorded`, never `not_held` (invariant 17)."""

from collections.abc import Sequence
from datetime import date

from core.models.resolution import Appointment, Licence, Placement


def _live[W: (Licence, Appointment)](rows: Sequence[W], on: date) -> list[W]:
    return [
        r
        for r in rows
        if (r.effective_from is None or r.effective_from <= on)
        and (r.effective_to is None or on <= r.effective_to)
    ]


def _lapsed[W: (Licence, Appointment)](rows: Sequence[W], on: date) -> bool:
    return any(r.effective_to is not None and r.effective_to < on for r in rows)


def _held_or[W: (Licence, Appointment)](rows: Sequence[W], on: date) -> str:
    if _live(rows, on):
        return "held"
    return "lapsed" if _lapsed(rows, on) else "not_recorded"


# VERIFY: surplus paper needs a surplus-lines licence (docs/verify.md).
def _licence(lics: list[Licence], paper: str | None, on: date) -> str:
    base = _held_or(lics, on)
    if base != "held" or paper != "surplus":
        return base
    flags = [lic.surplus_lines for lic in _live(lics, on)]
    if True in flags:
        return "held"
    return "not_held" if False in flags else "not_recorded"


# VERIFY: the line of authority is read from the licence row, not the appointment (docs/verify.md).
# VERIFY: `loa_codes` is free text and the line is an LOB code: no vocabulary links them, so only an
# exact match is evidence. A non-match is never "not held": it is "we cannot compare" (docs/verify.md).
def _loa(live_lics: list[Licence], lob: str) -> tuple[str, str]:
    codes = {c for lic in live_lics for c in (lic.loa_codes or ())}
    if not codes:
        return "not_recorded", "no_record"  # NULL or empty is not "no authority"
    return ("held", "") if lob in codes else ("not_recorded", "vocabulary_missing")


_REASON = {"not_recorded": "no_record", "lapsed": "lapsed", "not_held": "not_held"}


def placement_status(  # noqa: PLR0913
    jurisdiction: str,
    lob: str,
    carrier_id: str,
    paper: str | None,
    licences: Sequence[Licence],
    appointments: Sequence[Appointment],
    as_of: date,
) -> Placement:
    lics = [x for x in licences if x.jurisdiction == jurisdiction]
    apps = [
        a for a in appointments if a.carrier_id == carrier_id and a.jurisdiction == jurisdiction
    ]
    live_apps = _live(apps, as_of)
    loa, loa_reason = _loa(_live(lics, as_of), lob)
    out = {
        "licence": _licence(lics, paper, as_of),
        "appointment": _held_or(apps, as_of),
        "loa": loa,
    }
    why = {"loa": loa_reason}
    warnings = tuple(f"{k}:{why.get(k) or _REASON[v]}" for k, v in out.items() if v != "held")
    kind = live_apps[0].appointment_type if live_apps else None
    return Placement(
        out["licence"], out["appointment"], out["loa"], kind, paper or "unknown", warnings
    )
