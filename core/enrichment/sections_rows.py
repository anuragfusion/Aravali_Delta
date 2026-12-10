"""A sections reading to appetite row drafts, in code (owner plan 2026-12-10, Day 2).

The model names headings, classes and conditions. Three things are decided here, none by the model:

1. WHAT STANDS. A class or condition (and a heading) must be on the chunk's own text, compared after
   the normalisation the hashes see and a hyphen join: a name that wraps a line still verifies, so a
   failure means the model wrote something the page does not print. What fails makes no row, is listed
   in `unverified` for review, and is counted.
2. THE LEVEL. It comes from the heading through the level-words table (`level_words.resolve_level`).
   A heading that is null, unmapped or not on the chunk gives `unknown` and says why; the row is
   still made: no heading means the level is not known, not that it is not a class.
3. THE VERSION is the caller's (`reader_version`): it keys a re-enrich.

Every row from this reader is `needs_review` (ADR 0018, ADR 0038 addendum). What the model was unsure
of (`uncertain`) is carried through, never dropped. Tenant, authority, scope and state are in no field
here: they are the delta engine's, as for every draft.
"""

import re
from dataclasses import dataclass

from core.chunking.sections_schema import SectionsReading, Unsure
from core.chunking.vision import norm
from core.enrichment.level_words import Key, LevelRow, resolve_level
from core.enrichment.wording import UNKNOWN_CONFIDENCE
from core.hashing.normalise import normalise
from core.models.appetite import AppetiteDraft
from core.models.ingest import IncomingChunk

HEADING_NOT_IN_CHUNK = "heading_not_in_chunk"
NO_LINE = "no_line_of_business"  # a row needs a line (as for a table column that names none)
NOT_IN_CHUNK = "not_in_chunk"
_WRAP = re.compile(r"(\w)-[ \t]*\n[ \t]*(\w)")


@dataclass(frozen=True)
class Context:
    carrier: str | None
    lobs: tuple[str, ...]  # the lines of business the page states; empty: no row can be made


@dataclass(frozen=True)
class SectionRow:
    draft: AppetiteDraft
    review_reason: str | None  # why the level is unknown (None: the table gave it)
    heading: str | None


@dataclass(frozen=True)
class SectionCondition:
    heading: str | None
    text: str


@dataclass(frozen=True)
class Unverified:
    kind: str  # class | condition | heading
    text: str
    reason: str


@dataclass(frozen=True)
class SectionDrafts:
    rows: tuple[SectionRow, ...] = ()
    conditions: tuple[SectionCondition, ...] = ()
    unverified: tuple[Unverified, ...] = ()
    uncertain: tuple[Unsure, ...] = ()
    dropped_blank: int = 0
    needs_review: bool = True  # always: a label can be proved on the page, a level cannot

    def counts(self) -> dict[str, int]:
        kinds = [u.kind for u in self.unverified]
        return {
            "rows": len(self.rows),
            "classes_unverified": kinds.count("class"),
            "conditions_verified": len(self.conditions),
            "conditions_unverified": kinds.count("condition"),
            "headings_unverified": kinds.count("heading"),
            "uncertain": len(self.uncertain),
            "dropped_blank": self.dropped_blank,
        }


def _forms(text: str) -> set[str]:
    """The ways a string can read once a wrapped hyphen is joined or kept, or every hyphen is gone."""
    base = normalise(text)
    kept = _WRAP.sub(r"\1-\2", base)
    joined = _WRAP.sub(r"\1\2", base)
    return {f" {norm(x)} " for x in (kept, joined, kept.replace("-", ""), joined.replace("-", ""))}


def _on_chunk(span: str, page: set[str]) -> bool:
    return any(f in p for f in _forms(span) for p in page if f.strip())


def _section(
    s_heading: str | None, page: set[str], out: list[Unverified]
) -> tuple[str | None, str | None]:
    """(the heading to use for the level, an overriding reason). An invented heading is no level word."""
    if s_heading is None or _on_chunk(s_heading, page):
        return s_heading, None
    out.append(Unverified("heading", s_heading, NOT_IN_CHUNK))
    return None, HEADING_NOT_IN_CHUNK


def rows_from_reading(
    reading: SectionsReading, chunk: IncomingChunk, table: dict[Key, LevelRow], ctx: Context
) -> SectionDrafts:
    if chunk.page_start is None:
        raise ValueError("a chunk with no page cannot be cited (invariant 11)")
    page = _forms(chunk.text)
    rows: list[SectionRow] = []
    conditions: list[SectionCondition] = []
    bad: list[Unverified] = []
    for s in reading.cleaned().sections:
        heading, why = _section(s.heading, page, bad)
        choice = resolve_level(None, ctx.carrier, heading, table)
        reason = why or choice.review_reason
        confidence = UNKNOWN_CONFIDENCE if choice.confidence is None else choice.confidence
        for c in s.classes:
            if not _on_chunk(c.label, page):
                bad.append(Unverified("class", c.label, NOT_IN_CHUNK))
            elif not ctx.lobs:
                bad.append(Unverified("class", c.label, NO_LINE))
            else:
                rows += [
                    SectionRow(
                        AppetiteDraft(
                            lob,
                            c.label,
                            choice.level,
                            heading or "",
                            confidence,
                            c.label,
                            chunk.page_start,
                        ),  # fmt: skip
                        reason,
                        heading,
                    )
                    for lob in ctx.lobs
                ]
        for t in s.conditions:
            if _on_chunk(t.text, page):
                conditions.append(SectionCondition(heading, t.text))
            else:
                bad.append(Unverified("condition", t.text, NOT_IN_CHUNK))
    return SectionDrafts(
        tuple(rows), tuple(conditions), tuple(bad), tuple(reading.uncertain), reading.dropped_blank
    )
