"""Tier 2: which jurisdictions a chunk's own words name, and the mode that makes (docs/05). Pure.

The asymmetry that shapes every rule here: MISSING a state is safe (the chunk is `unknown`, a
visible coverage gap), INVENTING one is not (a producer is told a carrier writes where it may not).
So an ambiguous token is not read, a negated state is never an inclusion, and an exception list
that cannot be fully read stops an expansion rather than being skipped (invariants 2 and 17).
"""

import re
from dataclasses import dataclass, replace

from core.enrichment.reference import Context, Reference
from core.models.appetite import AppetiteDraft, Condition, Scope
from core.models.ingest import IncomingChunk

# Every two-letter code must sit in a list ("CA, FL & NY") or follow a cue word ("except HI"): so "PR"
# in "Advertising & PR", "CT" in "CT scan" and "NY" in a street address are never read.
_ABBR = re.compile(r"(?<![A-Za-z0-9.])[A-Z]{2}(?![A-Za-z0-9])")
_SEP = re.compile(r"\s*(?:,|/|&|;|,?\s+and)\s*")
_CUE = re.compile(
    r"(?:except|excluding|excludes|other than|not in|states?:|state of|in|only)\s+$", re.I
)
# VERIFY: a state in a clause with a negation word is refused, not included (docs/verify.md)
# VERIFY: a state is an inclusion only if its clause speaks of availability (docs/verify.md)
_AVAILABILITY = re.compile(
    r"\b(?:available|availability|write|writes|written|eligible|eligibility|offered|offers"
    r"|appetite|licensed|operate|operates|admitted|approved|only|bind|binding|accept|accepts|accepted)\b",
    re.I,
)
_NOTE_MARK = re.compile(r"\b(?:Row|Table|Class) note:")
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
# VERIFY: negation/hedge words that turn "all states" into varies (docs/verify.md)
# "All products may NOT be available in all states" says the opposite of full coverage. A negation
# or a hedge in the same clause as "all states" means it is not a statement of coverage everywhere.
_BEFORE_ALL = re.compile(
    r"\b(?:not|no|never|cannot|can't|don't|doesn't|isn't|aren't|may|might|could|generally|typically"
    r"|usually|sometimes|ineligible|unavailable)\b",
    re.I,
)
_AFTER_ALL = re.compile(r"\b(?:subject to|may|might|could|depending|depends|varies|vary)\b", re.I)
_EXCEPT = re.compile(r"\b(?:except(?:\s+for)?|excluding|other than|with the exception of)\b", re.I)
_MONOPOLISTIC = re.compile(r"\bmonopolistic\b", re.I)
_VARIES = re.compile(
    r"\bvar(?:y|ies)\s+(?:by|from|per)\s+(?:state|jurisdiction|province)|\bstate[- ]specific\b"
    r"|\bdiffers?\s+(?:by|in)\s+(?:state|jurisdiction|(?-i:[A-Z]{2})\b)|\bmay\s+vary\b"
    r"|\bstate[- ]by[- ]state\b|\bsubject to state\b",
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
    note_mentions: tuple[str, ...] = ()  # states named only in a note: kept, not applied
    inherited: bool = False  # the states came from the document's title, not from this chunk
    partial: str | None = None  # inherited from a title covering part of the state (ADR 0043)


def _sentence(text: str, pos: int, end: int | None = None) -> str:
    a = max((text.rfind(c, 0, pos) for c in ".;\n"), default=-1) + 1
    m = _BOUND.search(text, end if end is not None else pos)
    return " ".join(text[a : m.start() if m else len(text)].split())[:240]


# VERIFY: a state name followed by City/County, or by a parenthetical exclusion, is a part of a state
# and is not read as the state (docs/verify.md)
_NARROWED = re.compile(
    r"\s+(?:city|county|parish|borough)\b|\s*(?:state\s*)?\(\s*(?:excludes?|excluding|except)\b",
    re.I,
)


def _narrowed(after: str) -> bool:
    return _NARROWED.match(after) is not None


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
        if _CUE.search(text[max(0, m.start() - 14) : m.start()]) or _linked(text, cands, i)
    ]


def find_hits(text: str, ref: Reference, country: str | None) -> list[Hit]:
    """Names anywhere; abbreviations only against the source's country; ambiguous ones only in a
    list or after a cue. Overlaps are dropped. Gazetteer matching reads a city or company name that
    contains a state name as that state (docs/verify.md)."""
    found = sorted(_name_hits(text, ref) + _abbr_hits(text, country, ref), key=lambda h: h.start)
    out: list[Hit] = []
    for h in found:
        if _narrowed(text[h.end :]):
            continue
        if not out or h.start >= out[-1].end:
            out.append(h)
    return out


def _is_negated(text: str, start: int) -> bool:
    a = max((text.rfind(c, 0, start) for c in ".;\n"), default=-1) + 1
    return _NEGATION.search(text[a:start]) is not None


def _in_scope(text: str, h: Hit) -> bool:
    """The hit's own clause says something about availability, so this is a statement of where the
    carrier writes and not an address, a product name or an incidental mention."""
    a = max((text.rfind(c, 0, h.start) for c in ".;\n"), default=-1) + 1
    end = _BOUND.search(text, h.end)
    return _AVAILABILITY.search(text[a : end.start() if end else len(text)]) is not None


def _listed(text: str, hits: list[Hit]) -> Resolved:
    inc = sorted({h.code for h in hits if not _is_negated(text, h.start) and _in_scope(text, h)})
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


NOT_VERIFIED = "reference value not verified"  # the one reason that re-running can later fix
NO_LINE = "no line of business"  # verifying a value will not fix this: the line is what is missing


def _by_reference(
    universe: list[str], ref: Reference, lob: str | None
) -> tuple[list[str] | None, str]:
    """Subtract the monopolistic set, but only from VERIFIED values: one NULL and nothing expands."""
    if lob is None:
        return (
            None,
            NO_LINE,
        )  # private_market is per line: with no line there is nothing to subtract
    values = {c: ref.private_market.get((c, lob)) for c in universe}
    if any(v is None for v in values.values()):
        return None, NOT_VERIFIED
    return sorted(c for c, v in values.items() if v), ""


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
    base, why = _by_reference(universe, ref, ctx.lob) if mono else (universe, "")
    if base is None:
        return Resolved(mode, expression=ev, exclusions=tuple(named), evidence=ev, note=why)
    codes = tuple(c for c in base if c not in named)
    return Resolved(mode, codes, expression=ev, exclusions=tuple(named), evidence=ev)


def _hedged(text: str, all_: re.Match[str]) -> bool:
    """True if a negation or hedge sits in the same clause as the "all states" phrase."""
    a = max((text.rfind(c, 0, all_.start()) for c in ".;\n"), default=-1) + 1
    end = _BOUND.search(text, all_.end())
    clause_end = end.start() if end else len(text)
    return bool(
        _BEFORE_ALL.search(text[a : all_.start()])
        or _AFTER_ALL.search(text[all_.end() : clause_end])
    )


def resolve(text: str, ref: Reference, ctx: Context) -> Resolved:
    """The mode and the jurisdiction array for one chunk's text. Deterministic; no model.

    Text from "Row note:", "Table note:" or "Class note:" to the end of its line qualifies one cell or one table, not
    the chunk (a row note can say "WC available: AZ and NV only" about one line of business). States
    named there are recorded as `note_mentions` and never applied to the chunk's array."""
    body_lines, note_lines = [], []
    for ln in text.split("\n"):
        m = _NOTE_MARK.search(ln)  # a note runs from its marker to the end of its line
        body_lines.append(ln[: m.start()] if m else ln)
        if m:
            note_lines.append(ln[m.start() :])
    body, notes = "\n".join(body_lines), "\n".join(note_lines)
    mentioned = tuple(sorted({h.code for h in find_hits(notes, ref, ctx.country)}))
    return replace(_resolve_body(body, ref, ctx), note_mentions=mentioned)


def _resolve_body(text: str, ref: Reference, ctx: Context) -> Resolved:
    all_ = _ALL.search(text)
    if all_ and _hedged(text, all_):
        note = "a hedged or negated 'all states' is not a statement of coverage"
        return Resolved(
            "varies_unspecified", evidence=_sentence(text, all_.start(), all_.end()), note=note
        )
    if all_:
        return _all_states(text, all_, ref, ctx)
    varies = _VARIES.search(text)
    if varies:
        return Resolved("varies_unspecified", evidence=_sentence(text, varies.start()))
    return _listed(text, find_hits(text, ref, ctx.country))


# ---- a row's scope, from its chunk (moved from appetite_rows.py, ADR 0056) ----

EXCLUDING = ("all_except", "explicit_exclusion")


def scopes(chunk: IncomingChunk) -> tuple[Scope, ...]:
    """The rows' scope. Only a stated or an already-expanded list becomes states; anything else is one
    row with no state (invariant 2). An exclusion nobody expanded is never "all states"."""
    mode = chunk.jurisdiction_mode
    states = chunk.jurisdictions
    resolution = (chunk.provenance.get("scope_resolution") or {}).get("value")
    excluded = tuple(chunk.jurisdiction_exclusions)
    if mode == "explicit_inclusion" and states:
        partial = (chunk.provenance.get("jurisdiction_partial") or {}).get("value")
        return tuple(Scope(c, mode, "expanded", partial=partial) for c in states)
    if mode in EXCLUDING:
        if states and resolution == "expanded":
            return tuple(Scope(c, mode, "expanded", excluded) for c in states)
        if not states and resolution == "blocked_on_reference":
            return (Scope(None, mode, "blocked_on_reference", excluded),)
        return (Scope(None, "unknown", "unknown", excluded),)
    if mode == "varies_unspecified":
        return (Scope(None, mode, "unknown"),)
    return (Scope(None, "unknown", "unknown"),)


def draft_scopes(c: IncomingChunk, d: AppetiteDraft) -> tuple[tuple[Scope, ...], Condition | None]:
    """The scopes one draft is written with. A row whose own note says where it does not apply, in a
    chunk that states no where, is `explicit_exclusion` with those states: they were read, and "we
    cannot expand it yet" is not "nothing is known". Against states the chunk does state, the two are
    not merged by guessing: the chunk's stay, and the exclusion is returned as an unresolved note."""
    base = scopes(c)
    if not d.excluded:
        return base, None
    if all(s.mode == "unknown" for s in base):
        return (Scope(None, "explicit_exclusion", "blocked_on_reference", d.excluded),), None
    return base, Condition("exclusion_not_applied", d.footnote or "", d.lob_code)
