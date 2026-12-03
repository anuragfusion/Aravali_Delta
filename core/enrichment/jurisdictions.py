"""Tier 2: which jurisdictions a chunk's own words name, and the mode that makes (docs/05). Pure.

The asymmetry that shapes every rule here: MISSING a state is safe (the chunk is `unknown`, a
visible coverage gap), INVENTING one is not (a producer is told a carrier writes where it may not).
So an ambiguous token is not read, a negated state is never an inclusion, and an exception list
that cannot be fully read stops an expansion rather than being skipped (invariants 2 and 17).
"""

import re
from dataclasses import dataclass

from core.enrichment.reference import Context, Reference

# Two-letter codes that are also ordinary words or common abbreviations: read only as part of a
# list ("CA, OR, WA") or straight after a cue word ("except HI"), never alone.
# VERIFY: which codes are ambiguous, and the list/cue rule that reads them (docs/verify.md)
_AMBIGUOUS = frozenset(
    "OR IN ME OK HI OH AS ID LA CO MA PA MI MO NE DE AL AR MD NB NS ON PE SK NU NT AB BC MB".split()
)
_ABBR = re.compile(r"(?<![A-Za-z0-9.])[A-Z]{2}(?![A-Za-z0-9])")
_SEP = re.compile(r"\s*(?:,|/|&|;|,?\s+and)\s*")
_CUE = re.compile(
    r"(?:except|excluding|excludes|other than|not in|states?:|state of|in|only)\s+$", re.I
)
# VERIFY: a state in a clause with a negation word is refused, not included (docs/verify.md)
_NEGATION = re.compile(
    r"\b(?:not|no|never|cannot|can't|ineligible|excluded?|excluding|except|exception|unavailable"
    r"|prohibited|declined?|don't|doesn't)\b",
    re.I,
)
# VERIFY: "nationwide" and "all states" mean the 51 states and DC, never territories (docs/05)
_ALL = re.compile(
    r"\b(?:all|every|any)\s+(?:(?:50|fifty)\s+)?(?:u\.?s\.?\s+)?(?:non-?monopolistic\s+)?"
    r"(?:states|provinces)\b|\bnationwide\b",
    re.I,
)
_EXCEPT = re.compile(r"\b(?:except(?:\s+for)?|excluding|other than|with the exception of)\b", re.I)
_MONOPOLISTIC = re.compile(r"\bmonopolistic\b", re.I)
_VARIES = re.compile(
    r"\bvar(?:y|ies)\s+(?:by|from|per)\s+(?:state|jurisdiction|province)|\bstate[- ]specific\b"
    r"|\bdiffers?\s+by\s+(?:state|jurisdiction)|\bstate[- ]by[- ]state\b|\bsubject to state\b",
    re.I,
)
_FILLER = frozenset("the state states province provinces of and or only".split())
_ALIASES = {
    "washington, dc": "US-DC",
    "washington d.c.": "US-DC",
    "washington dc": "US-DC",
    "district of columbia": "US-DC",
    "québec": "CA-QC",
    "us virgin islands": "US-VI",
    "virgin islands": "US-VI",
}
_BOUND = re.compile(r"[.;\n]")


@dataclass(frozen=True)
class Hit:
    code: str
    start: int
    end: int


@dataclass(frozen=True)
class Resolved:
    mode: str
    jurisdictions: tuple[str, ...] = ()
    expression: str | None = None
    exclusions: tuple[str, ...] = ()
    evidence: str | None = None
    note: str | None = None  # why an expansion did not happen


def _sentence(text: str, pos: int, end: int | None = None) -> str:
    a = max((text.rfind(c, 0, pos) for c in ".;\n"), default=-1) + 1
    m = _BOUND.search(text, end if end is not None else pos)
    return " ".join(text[a : m.start() if m else len(text)].split())[:240]


def _name_hits(text: str, ref: Reference) -> list[Hit]:
    names = {j.name.lower(): j.code for j in ref.jurisdictions} | _ALIASES
    order = sorted(names, key=len, reverse=True)  # longest first: "West Virginia" before "Virginia"
    rx = re.compile(r"(?<![a-z])(?:" + "|".join(map(re.escape, order)) + r")(?![a-z])")
    return [Hit(names[m.group()], m.start(), m.end()) for m in rx.finditer(text.lower())]


def _linked(text: str, cands: list[re.Match[str]], i: int) -> bool:
    gaps = [text[cands[i - 1].end() : cands[i].start()]] if i else []
    gaps += [text[cands[i].end() : cands[i + 1].start()]] if i + 1 < len(cands) else []
    return any(_SEP.fullmatch(g) for g in gaps)


def _abbr_hits(text: str, country: str | None, ref: Reference) -> list[Hit]:
    if country is None:
        return []  # "CA" is California or Canada: without the source's country it is not read
    codes = {j.code.split("-")[1]: j.code for j in ref.jurisdictions if j.country == country}
    cands = [m for m in _ABBR.finditer(text) if m.group() in codes]
    return [
        Hit(codes[m.group()], m.start(), m.end())
        for i, m in enumerate(cands)
        if m.group() not in _AMBIGUOUS
        or _CUE.search(text[max(0, m.start() - 14) : m.start()])
        or _linked(text, cands, i)
    ]


def find_hits(text: str, ref: Reference, country: str | None) -> list[Hit]:
    """Names anywhere; abbreviations only against the source's country; ambiguous ones only in a
    list or after a cue. Overlaps are dropped. Gazetteer matching reads a city or company name that
    contains a state name as that state (docs/verify.md)."""
    found = sorted(_name_hits(text, ref) + _abbr_hits(text, country, ref), key=lambda h: h.start)
    out: list[Hit] = []
    for h in found:
        if not out or h.start >= out[-1].end:
            out.append(h)
    return out


def _is_negated(text: str, start: int) -> bool:
    a = max((text.rfind(c, 0, start) for c in ".;\n"), default=-1) + 1
    return _NEGATION.search(text[a:start]) is not None


def _listed(text: str, hits: list[Hit]) -> Resolved:
    inc = sorted({h.code for h in hits if not _is_negated(text, h.start)})
    exc = sorted({h.code for h in hits if _is_negated(text, h.start)})
    first = hits[0].start if hits else 0
    ev = _sentence(text, first) if hits else None
    if inc:
        return Resolved("explicit_inclusion", tuple(inc), exclusions=tuple(exc), evidence=ev)
    # states named only to be refused say nothing about where the carrier DOES write
    return Resolved("unknown", expression=ev if exc else None, exclusions=tuple(exc), evidence=ev)


def _tail(text: str, cue: re.Match[str], hits: list[Hit]) -> tuple[list[str], bool] | None:
    """The exception list after "except": every item must be a state or "monopolistic", else None
    (an exception that cannot be read must stop the expansion, never be skipped)."""
    end = _BOUND.search(text, cue.end())
    tail_end = end.start() if end else len(text)
    codes, mono = [], False
    for item in re.split(r",|/|&|\band\b|\bor\b", text[cue.end() : tail_end]):
        if not item.strip():
            continue
        start = cue.end() + text[cue.end() : tail_end].index(item)
        inside = [h for h in hits if start <= h.start and h.end <= start + len(item)]
        rest = re.sub(r"[^a-z ]", " ", _blank(item, start, inside).lower()).split()
        is_mono = bool(_MONOPOLISTIC.search(item))
        rest = [
            w
            for w in rest
            if w not in _FILLER and not re.fullmatch(r"non-?monopolistic|monopolistic", w)
        ]
        if rest or not (inside or is_mono):
            return None
        codes += [h.code for h in inside]
        mono = mono or is_mono
    return (sorted(set(codes)), mono) if codes or mono else None  # "except" and nothing readable


def _blank(item: str, start: int, inside: list[Hit]) -> str:
    out = list(item)
    for h in inside:
        for i in range(h.start - start, h.end - start):
            out[i] = " "
    return "".join(out)


def _by_reference(universe: list[str], ref: Reference, lob: str | None) -> list[str] | None:
    """Subtract the monopolistic set, but only from VERIFIED values: one NULL and nothing expands."""
    if lob is None:
        return None  # private_market is per line: with no line there is nothing to subtract
    values = {c: ref.private_market.get((c, lob)) for c in universe}
    if any(v is None for v in values.values()):
        return None
    return sorted(c for c, v in values.items() if v)


def _all_states(text: str, all_: re.Match[str], ref: Reference, ctx: Context) -> Resolved:
    said = all_.group().lower()
    country = "CA" if "province" in said else "US" if "state" in said else ctx.country
    ev = _sentence(text, all_.start(), all_.end())
    hits = find_hits(text, ref, country or ctx.country)
    cue = _EXCEPT.search(text, all_.end())
    if cue and cue.start() > (_BOUND.search(text, all_.end()) or cue).start():
        cue = None
    mono = bool(_MONOPOLISTIC.search(said))
    named: list[str] = []
    if cue:
        parsed = _tail(text, cue, hits)
        if parsed is None:
            mode = "explicit_exclusion"
            return Resolved(mode, expression=ev, evidence=ev, note="an exception could not be read")
        named, mono = parsed[0], mono or parsed[1]
    mode = "all_except" if mono else "explicit_exclusion" if cue else "explicit_inclusion"
    if country is None:
        return Resolved(
            mode, expression=ev, exclusions=tuple(named), evidence=ev, note="no country"
        )
    universe = ref.universe(country)
    base = _by_reference(universe, ref, ctx.lob) if mono else universe
    if base is None:
        return Resolved(
            mode,
            expression=ev,
            exclusions=tuple(named),
            evidence=ev,
            note="reference value not verified",
        )
    codes = tuple(c for c in base if c not in named)
    return Resolved(mode, codes, expression=ev, exclusions=tuple(named), evidence=ev)


def resolve(text: str, ref: Reference, ctx: Context) -> Resolved:
    """The mode and the jurisdiction array for one chunk's text. Deterministic; no model."""
    all_ = _ALL.search(text)
    if all_:
        return _all_states(text, all_, ref, ctx)
    varies = _VARIES.search(text)
    if varies:
        return Resolved("varies_unspecified", evidence=_sentence(text, varies.start()))
    return _listed(text, find_hits(text, ref, ctx.country))
