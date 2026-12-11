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

from core.chunking.sections_schema import ReadClass, ReadSection, SectionsReading, Unsure
from core.chunking.vision import norm
from core.enrichment.level_words import Key, LevelChoice, LevelRow, resolve_level
from core.enrichment.row_locality import has_tokens, is_symbol, nfkc, status_in_row
from core.enrichment.wording import UNKNOWN_CONFIDENCE
from core.hashing.normalise import normalise
from core.models.appetite import AppetiteDraft
from core.models.blocks import Page
from core.models.ingest import IncomingChunk

HEADING_NOT_IN_CHUNK = "heading_not_in_chunk"
NO_LINE = "no_line_of_business"  # a row needs a line (as for a table column that names none)
NOT_IN_CHUNK = "not_in_chunk"
STATUS_NOT_IN_ROW = "status_not_in_row"
CLASS_NOT_IN_SECTION = "class_label_not_in_section"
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
    level_source: str | None = None  # status | heading | None: what decided the level


@dataclass(frozen=True)
class SectionCondition:
    heading: str | None
    text: str


@dataclass(frozen=True)
class SectionRowCondition:
    class_label: str
    text: str
    heading: str | None


@dataclass(frozen=True)
class Unverified:
    kind: str  # class | condition | heading | status | row_condition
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
    row_conditions: tuple[SectionRowCondition, ...] = ()
    headings: tuple[str, ...] = ()  # the verified headings of the page, for a later legend step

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
            "statuses_unverified": kinds.count("status"),
            "row_conditions_verified": len(self.row_conditions),
            "row_conditions_unverified": kinds.count("row_condition"),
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


@dataclass(frozen=True)
class PageGeometry:
    page: Page
    row_tol: float | None  # None: unmeasured, so no status is ever in-row (fail closed)


@dataclass(frozen=True)
class _Gate:
    chunk: IncomingChunk
    page: set[str]
    table: dict[Key, LevelRow]
    ctx: Context
    geo: PageGeometry | None
    page_no: int


def _status_ok(status: str, label: str, g: _Gate, bad: list[Unverified]) -> bool:
    """On the chunk, then in the label's own row. No geometry or tolerance is never "in the row"."""
    if is_symbol(status):
        on = has_tokens(nfkc(g.chunk.text).split(), nfkc(status).split())
    else:
        on = _on_chunk(status, g.page)
    if not on:
        bad.append(Unverified("status", status, NOT_IN_CHUNK))
        return False
    geo = g.geo
    if (
        geo is not None
        and geo.row_tol is not None
        and status_in_row(geo.page, label, status, geo.row_tol)
    ):
        return True
    bad.append(Unverified("status", status, STATUS_NOT_IN_ROW))
    return False


def _status_choice(
    c: ReadClass, head: LevelChoice, g: _Gate, bad: list[Unverified]
) -> tuple[LevelChoice, str | None]:
    """The class's level and where it came from. A status the table maps wins over the heading."""
    if c.printed_status and _status_ok(c.printed_status, c.label, g, bad):
        own = resolve_level(None, g.ctx.carrier, c.printed_status, g.table)
        if own.source != "none":
            return own, "status"
    return head, (None if head.source == "none" else "heading")


def _class_rows(
    c: ReadClass, heading: str | None, why: str | None, g: _Gate, head: LevelChoice
) -> tuple[list[SectionRow], list[Unverified]]:
    bad: list[Unverified] = []
    if not _on_chunk(c.label, g.page):
        return [], [Unverified("class", c.label, NOT_IN_CHUNK)]
    if not g.ctx.lobs:
        return [], [Unverified("class", c.label, NO_LINE)]
    choice, src = _status_choice(c, head, g, bad)
    reason = (why if src != "status" else None) or choice.review_reason
    conf = UNKNOWN_CONFIDENCE if choice.confidence is None else choice.confidence
    return [
        SectionRow(
            AppetiteDraft(lob, c.label, choice.level, heading or "", conf, c.label, g.page_no),
            reason,
            heading,
            src,
        )
        for lob in g.ctx.lobs
    ], bad


def _row_conditions(
    s: ReadSection, heading: str | None, g: _Gate
) -> tuple[list[SectionRowCondition], list[Unverified]]:
    labels = {norm(normalise(c.label)) for c in s.classes}
    ok: list[SectionRowCondition] = []
    bad: list[Unverified] = []
    for r in s.row_conditions:
        if norm(normalise(r.class_label)) not in labels:
            bad.append(Unverified("row_condition", r.text, CLASS_NOT_IN_SECTION))
        elif not _on_chunk(r.text, g.page):
            bad.append(Unverified("row_condition", r.text, NOT_IN_CHUNK))
        else:
            ok.append(SectionRowCondition(r.class_label, r.text, heading))
    return ok, bad


def rows_from_reading(
    reading: SectionsReading,
    chunk: IncomingChunk,
    table: dict[Key, LevelRow],
    ctx: Context,
    geo: PageGeometry | None,
) -> SectionDrafts:
    if chunk.page_start is None:
        raise ValueError("a chunk with no page cannot be cited (invariant 11)")
    g = _Gate(chunk, _forms(chunk.text), table, ctx, geo, chunk.page_start)
    rows: list[SectionRow] = []
    conditions: list[SectionCondition] = []
    row_conds: list[SectionRowCondition] = []
    heads: list[str] = []
    bad: list[Unverified] = []
    for s in reading.cleaned().sections:
        heading, why = _section(s.heading, g.page, bad)
        if heading and heading not in heads:
            heads.append(heading)
        head = resolve_level(None, ctx.carrier, heading, table)
        for c in s.classes:
            r, b = _class_rows(c, heading, why or head.review_reason, g, head)
            rows += r
            bad += b
        for t in s.conditions:
            if _on_chunk(t.text, g.page):
                conditions.append(SectionCondition(heading, t.text))
            else:
                bad.append(Unverified("condition", t.text, NOT_IN_CHUNK))
        ok, b = _row_conditions(s, heading, g)
        row_conds += ok
        bad += b
    return SectionDrafts(
        tuple(rows),
        tuple(conditions),
        tuple(bad),
        tuple(reading.uncertain),
        reading.dropped_blank,
        row_conditions=tuple(row_conds),
        headings=tuple(heads),
    )
