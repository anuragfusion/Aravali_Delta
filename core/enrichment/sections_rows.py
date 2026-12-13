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
from core.config.settings import WrapGeometry
from core.enrichment.label_wrap import (
    LABEL_SPLIT_ACROSS_CHUNKS as LABEL_SPLIT_ACROSS_CHUNKS,
)
from core.enrichment.label_wrap import wrapped_occurrences, wrapped_reason
from core.enrichment.level_words import Key, LevelChoice, LevelRow, resolve_level
from core.enrichment.row_locality import (
    has_tokens,
    heading_above,
    is_symbol,
    nfkc,
    status_in_row,
)
from core.enrichment.wording import UNKNOWN_CONFIDENCE
from core.hashing.normalise import normalise
from core.models.appetite import AppetiteDraft
from core.models.blocks import Page
from core.models.ingest import IncomingChunk

HEADING_NOT_IN_CHUNK = "heading_not_in_chunk"
HEADING_NOT_ABOVE_CLASSES = (
    "heading_not_above_classes"  # printed on the page, not over this section
)
NO_LINE = "no_line_of_business"  # a row needs a line (as for a table column that names none)
NOT_IN_CHUNK = "not_in_chunk"
NOT_ON_PAGE = "not_on_page"  # a printed line (page-local) that is not in this page's text
STATUS_NOT_IN_ROW = "status_not_in_row"
CLASS_NOT_IN_SECTION = "class_label_not_in_section"
_WRAP = re.compile(r"(\w)-[ \t]*\n[ \t]*(\w)")


@dataclass(frozen=True)
class Context:
    carrier: str | None
    lobs: tuple[
        str, ...
    ]  # the line(s) the owner names for the run; empty: no row without a section line
    page_text: str = (
        ""  # the page's reading-order text: page-local checks (a line); "" = chunk text
    )


@dataclass(frozen=True)
class SectionRow:
    draft: AppetiteDraft
    review_reason: str | None  # why the level is unknown (None: the table gave it)
    heading: str | None
    level_source: str | None = None  # status | heading | None: what decided the level
    lob_text: str | None = None  # the section's verified PRINTED line (text, never a code)
    lob_source: str | None = None  # "section" | "run" | None
    level_evidence: str | None = None  # the table row's evidence for the level (ADR 0054)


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
    kind: str  # class | condition | heading | status | row_condition | line_of_business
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
    wrapped: tuple[
        str, ...
    ] = ()  # "class:<label>" / "heading:<text>": verified only by the wrapped rule
    row_conditions: tuple[SectionRowCondition, ...] = ()
    headings: tuple[str, ...] = ()  # the verified headings of the page, for a later legend step
    lobs: tuple[str, ...] = ()  # the verified PRINTED lines of the page (text), dedup in order
    lob_named: int = 0  # sections whose printed line verified on the page
    lob_null: int = 0  # sections where the model gave no line
    # (label, verified printed status or None) for every class whose label stands on the chunk,
    # with or without a line: what a reader section chunk may print (ADR 0053)
    classes: tuple[tuple[str, str | None], ...] = ()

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
            "lob_named": self.lob_named,
            "lob_null": self.lob_null,
            "lob_unverified": kinds.count("line_of_business"),
        }


def text_forms(text: str) -> set[str]:
    """The ways a string can read once a wrapped hyphen is joined or kept, or every hyphen is gone."""
    base = normalise(text)
    kept = _WRAP.sub(r"\1-\2", base)
    joined = _WRAP.sub(r"\1\2", base)
    return {f" {norm(x)} " for x in (kept, joined, kept.replace("-", ""), joined.replace("-", ""))}


def on_text(span: str, page: set[str]) -> bool:
    return any(f in p for f in text_forms(span) for p in page if f.strip())


def _heading_printed(h: str, pg: set[str], g: "_Gate") -> tuple[bool, bool]:
    """(printed on the page, and only by the wrapped rule)."""
    if on_text(h, pg):
        return True, False
    wrap = g.geo.wrap if g.geo else None
    if g.geo is not None and wrap is not None and wrapped_occurrences(g.geo.page, h, wrap):
        return True, True
    return False, False


def _section(
    s: ReadSection, pg: set[str], g: "_Gate", out: list[Unverified]
) -> tuple[str | None, str | None, bool]:
    """(the heading to use for the level, an overriding reason, verified only by the wrapped rule).
    An invented heading is no level word.

    On the chunk text it stands. The chunker removes a detected heading from the chunk, so a heading
    may instead stand on two parts: it is printed on the PAGE (existence), and it sits above every
    class of the section by y (relation). Existence does not prove the relation; no geometry or no
    classes cannot prove it.
    """
    h = s.heading
    if h is None or on_text(h, g.page):
        return h, None, False
    printed, by_wrap = _heading_printed(h, pg, g)
    if not printed or g.geo is None:
        out.append(Unverified("heading", h, NOT_IN_CHUNK))
        return None, HEADING_NOT_IN_CHUNK, False
    if heading_above(g.geo.page, h, [c.label for c in s.classes], g.geo.wrap):
        return h, None, by_wrap
    out.append(Unverified("heading", h, HEADING_NOT_ABOVE_CLASSES))
    return None, HEADING_NOT_ABOVE_CLASSES, False


def _line(printed: str | None, page: set[str], out: list[Unverified]) -> tuple[str | None, bool]:
    """(the verified printed line or None, True when the model named one). Checked on the PAGE."""
    if printed is None:
        return None, False
    if on_text(printed, page):
        return printed, True
    out.append(Unverified("line_of_business", printed, NOT_ON_PAGE))
    return None, True


@dataclass(frozen=True)
class _Head:
    heading: str | None
    why: str | None  # an overriding reason for an unknown level
    lob: str | None  # the section's verified printed line


@dataclass(frozen=True)
class PageGeometry:
    page: Page
    row_tol: float | None  # None: unmeasured, so no status is ever in-row (fail closed)
    wrap: WrapGeometry | None = None  # None: a wrapped label is never proved by geometry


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
        on = on_text(status, g.page)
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


def _lines_for(hd: _Head, g: _Gate) -> list[tuple[str, str]]:
    """(line, source) per row: the section's own printed line, else the lines the owner named."""
    if hd.lob is not None:
        return [(hd.lob, "section")]
    return [(lob, "run") for lob in g.ctx.lobs]


def _wrap_reason(label: str, g: _Gate) -> str | None:
    """None: the label is on the chunk's text or proved by the wrapped rule. Else why not."""
    if on_text(label, g.page):
        return None
    geo = g.geo
    return wrapped_reason(geo.page if geo else None, label, g.chunk.text, geo.wrap if geo else None)


def _class_rows(
    c: ReadClass, hd: _Head, g: _Gate, head: LevelChoice
) -> tuple[list[SectionRow], list[Unverified], bool]:
    """(rows, unverified, True when only the wrapped rule verified the label)."""
    bad: list[Unverified] = []
    why = _wrap_reason(c.label, g)
    if why is not None:
        return [], [Unverified("class", c.label, why)], False
    by_wrap = not on_text(c.label, g.page)
    lines = _lines_for(hd, g)
    if not lines:  # printed (so counted), but no line to make a row under
        return [], [Unverified("class", c.label, NO_LINE)], by_wrap
    choice, src = _status_choice(c, head, g, bad)
    reason = (hd.why if src != "status" else None) or choice.review_reason
    conf = UNKNOWN_CONFIDENCE if choice.confidence is None else choice.confidence
    # SHADOW ONLY: with a section line, `lob_code` is the PRINTED text, not a code. `lob_source ==
    # "section"` marks it; nothing writes these drafts live and no mapping to a code exists here.
    return (
        [
            SectionRow(
                AppetiteDraft(
                    lob, c.label, choice.level, hd.heading or "", conf, c.label, g.page_no
                ),
                reason,
                hd.heading,
                src,
                lob,
                how,
                choice.evidence,
            )
            for lob, how in lines
        ],
        bad,
        by_wrap,
    )


def _printed_class(c: ReadClass, g: _Gate) -> tuple[str, str | None] | None:
    """(label, status) when the label is verified; the status only when verified in the label's row.
    A throwaway list: the rows' own checks (and their counts) are `_class_rows`'s, unchanged."""
    if _wrap_reason(c.label, g) is not None:
        return None
    ok = c.printed_status is not None and _status_ok(c.printed_status, c.label, g, [])
    return c.label, (c.printed_status if ok else None)


def _row_conditions(
    s: ReadSection, heading: str | None, g: _Gate
) -> tuple[list[SectionRowCondition], list[Unverified]]:
    labels = {norm(normalise(c.label)) for c in s.classes}
    ok: list[SectionRowCondition] = []
    bad: list[Unverified] = []
    for r in s.row_conditions:
        if norm(normalise(r.class_label)) not in labels:
            bad.append(Unverified("row_condition", r.text, CLASS_NOT_IN_SECTION))
        elif not on_text(r.text, g.page):
            bad.append(Unverified("row_condition", r.text, NOT_IN_CHUNK))
        else:
            ok.append(SectionRowCondition(r.class_label, r.text, heading))
    return ok, bad


def _conditions(
    s: ReadSection, heading: str | None, g: _Gate
) -> tuple[list[SectionCondition], list[Unverified]]:
    ok = [SectionCondition(heading, t.text) for t in s.conditions if on_text(t.text, g.page)]
    bad = [
        Unverified("condition", t.text, NOT_IN_CHUNK)
        for t in s.conditions
        if not on_text(t.text, g.page)
    ]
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
    g = _Gate(chunk, text_forms(chunk.text), table, ctx, geo, chunk.page_start)
    pg = text_forms(ctx.page_text) if ctx.page_text else g.page  # a line is page-local
    rows: list[SectionRow] = []
    conditions: list[SectionCondition] = []
    row_conds: list[SectionRowCondition] = []
    heads: list[str] = []
    wrapped: list[str] = []
    bad: list[Unverified] = []
    sections = reading.cleaned().sections
    lines = [_line(s.line_of_business, pg, bad) for s in sections]
    for s, (lob, _) in zip(sections, lines, strict=True):
        heading, why, by_wrap = _section(s, pg, g, bad)
        wrapped += [f"heading:{heading}"] * by_wrap
        if heading and heading not in heads:
            heads.append(heading)
        head = resolve_level(None, ctx.carrier, heading, table)
        hd = _Head(heading, why or head.review_reason, lob)
        for c in s.classes:
            r, b, by_wrap = _class_rows(c, hd, g, head)
            rows += r
            bad += b
            wrapped += [f"class:{c.label}"] * by_wrap
        conds, b = _conditions(s, heading, g)
        conditions += conds
        ok, b2 = _row_conditions(s, heading, g)
        row_conds += ok
        bad += b + b2
    return SectionDrafts(
        tuple(rows),
        tuple(conditions),
        tuple(bad),
        tuple(reading.uncertain),
        reading.dropped_blank,
        row_conditions=tuple(row_conds),
        headings=tuple(heads),
        lobs=tuple(dict.fromkeys(t for t, _ in lines if t is not None)),
        lob_named=sum(t is not None for t, _ in lines),
        lob_null=sum(not said for _, said in lines),
        wrapped=tuple(wrapped),
        classes=tuple(p for s in sections for c in s.classes if (p := _printed_class(c, g))),
    )
