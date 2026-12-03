"""Tier 2: dates and class codes by pattern. Pure. A value that cannot be read without a guess is
left out (a chunk with no date is fine; a wrong date is not)."""

import re
from datetime import date

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        "january february march april may june july august september october november december".split()
    )
}
_MON = "|".join(_MONTHS) + "|" + "|".join(m[:3] for m in _MONTHS)
_LEAD = r"\beffective(?:\s+date)?\s*[:\-]?\s*(?:on\s+|as of\s+)?"
_NAMED = re.compile(
    _LEAD + rf"(?P<m>{_MON})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>\d{{4}})", re.I
)
_DAY_FIRST = re.compile(_LEAD + rf"(?P<d>\d{{1,2}})\s+(?P<m>{_MON})\.?,?\s+(?P<y>\d{{4}})", re.I)
_ISO = re.compile(_LEAD + r"(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})", re.I)
_NUMERIC = re.compile(_LEAD + r"(?P<a>\d{1,2})/(?P<b>\d{1,2})/(?P<y>\d{4})", re.I)


def _month(name: str) -> int:
    key = name.lower()
    return _MONTHS.get(key) or next(v for k, v in _MONTHS.items() if k.startswith(key))


def _make(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


# VERIFY: 01/02/2024 order differs US/CA; read only when the day exceeds 12 (docs/verify.md)
def _numeric(m: re.Match[str]) -> date | None:
    """01/02/2024 is 1 February in Canada and 2 January in the US: read only when the day is over
    12 so the order is not in doubt."""
    a, b, y = int(m["a"]), int(m["b"]), int(m["y"])
    if a > 12 >= b:
        return _make(y, b, a)
    if b > 12 >= a:
        return _make(y, a, b)
    return None


def find_effective_date(text: str) -> tuple[date, str] | None:
    """The first stated effective date: ("Effective January 1, 2024", "2024-01-01", ...)."""
    found: list[tuple[int, date, str]] = []
    for rx, make in (
        (_NAMED, lambda m: _make(int(m["y"]), _month(m["m"]), int(m["d"]))),
        (_DAY_FIRST, lambda m: _make(int(m["y"]), _month(m["m"]), int(m["d"]))),
        (_ISO, lambda m: _make(int(m["y"]), int(m["mo"]), int(m["d"]))),
        (_NUMERIC, _numeric),
    ):
        for m in rx.finditer(text):
            d = make(m)
            if d:
                found.append((m.start(), d, m.group().strip()))
    if not found:
        return None
    _, d, span = min(found, key=lambda f: f[0])
    return d, span


# VERIFY: digits per class-code system (NAICS 6, SIC 4, NCCI 4) (docs/verify.md)
_SYSTEMS = {"naics": 6, "sic": 4, "ncci": 4}  # digits per code
_CODES = re.compile(
    r"\b(?P<sys>NAICS|SIC|NCCI)\b(?:\s+(?:class(?:ification)?\s+)?codes?)?[\s:#]*"
    r"(?P<list>\d{4,6}(?:\s*(?:,|/|&|\band\b|\bor\b)\s*\d{4,6})*)",
    re.I,
)


def find_class_codes(text: str) -> list[str]:
    """ "SYSTEM:code" (docs/02: NAICS:238160), always with its system. A code with the wrong number of
    digits for its system is dropped; no code is ever inferred from another system (docs/05)."""
    out: list[str] = []
    for m in _CODES.finditer(text):
        system = m["sys"].lower()
        for code in re.findall(r"\d{4,6}", m["list"]):
            if len(code) == _SYSTEMS[system] and f"{system.upper()}:{code}" not in out:
                out.append(f"{system.upper()}:{code}")
    return out
