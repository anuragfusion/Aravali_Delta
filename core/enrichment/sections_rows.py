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
4. PAGE TEXT NEEDS LOCALITY (owner ruling 1, ADR 0055 B5; reader-wide). Whenever a check moves from
   the chunk's text to the PAGE's text, it must also prove WHERE on the page: a heading above its
   classes (`heading_above`), a status in its label's row (`status_in_row`), a class swallowed by a
   quarantined chunk placed once as whole runs (`grid.place_labels`). A fourth case adds its own.

Every row from this reader is `needs_review` (ADR 0018, ADR 0038 addendum). What the model was unsure
of (`uncertain`) is carried through, never dropped. Tenant, authority, scope and state are in no field
here: they are the delta engine's, as for every draft.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from core.chunking.grid import place_labels
from core.chunking.sections_schema import ReadClass, ReadSection, SectionsReading
from core.chunking.vision import norm, reading_order_text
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
from core.enrichment.sections_types import (
    Context as Context,
)
from core.enrichment.sections_types import (
    PageGeometry as PageGeometry,
)
from core.enrichment.sections_types import (
    SectionCondition as SectionCondition,
)
from core.enrichment.sections_types import (
    SectionDrafts as SectionDrafts,
)
from core.enrichment.sections_types import (
    SectionRow as SectionRow,
)
from core.enrichment.sections_types import (
    SectionRowCondition as SectionRowCondition,
)
from core.enrichment.sections_types import (
    Unverified as Unverified,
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
PAGE_LOCATED = "page_located"  # a class verified on the PAGE text, placed (ADR 0055 B5)
_WRAPPED = "wrapped"
_WRAP = re.compile(r"(\w)-[ \t]*\n[ \t]*(\w)")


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
    class of the section that some chunk of the page VERIFIES, by y (relation; ADR 0055 Step 3: one
    decision per section per page, so every chunk's rows agree). Existence does not prove the
    relation; no geometry or no verified class cannot prove it.
    """
    h = s.heading
    if h is None or on_text(h, g.page):
        return h, None, False
    printed, by_wrap = _heading_printed(h, pg, g)
    if not printed or g.geo is None:
        out.append(Unverified("heading", h, NOT_IN_CHUNK))
        return None, HEADING_NOT_IN_CHUNK, False
    if heading_above(g.geo.page, h, _page_verified(s, g), g.geo.wrap):
        return h, None, by_wrap
    out.append(Unverified("heading", h, HEADING_NOT_ABOVE_CLASSES))
    return None, HEADING_NOT_ABOVE_CLASSES, False


def _page_verified(s: ReadSection, g: "_Gate") -> list[str]:
    """The section's labels that ANY chunk of the page verifies (this chunk alone when the page's
    chunks are not given): the heading is proven on the page, once per section per page."""
    others = [_gate(c, g.table, g.ctx, g.geo) for c in g.ctx.page_chunks if c != g.chunk]
    return [
        c.label for c in s.classes if any(_verdict(c.label, x)[0] is None for x in [g, *others])
    ]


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
class _Gate:
    chunk: IncomingChunk
    page: set[str]
    table: dict[Key, LevelRow]
    ctx: Context
    geo: PageGeometry | None
    page_no: int
    elsewhere: set[str] | None = None  # every chunk's text forms; None: page verification closed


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


def page_context(ctx: Context, page: Page, chunks: Sequence[IncomingChunk]) -> Context:
    """The run's context for one page: its reading-order text and every chunk printed on it."""
    return replace(ctx, page_text=reading_order_text(page), page_chunks=tuple(chunks))


def _elsewhere(chunk: IncomingChunk, ctx: Context) -> set[str] | None:
    """The text forms of every chunk of the page, when THIS chunk is the page's first quarantined
    chunk (the one that swallowed the table's words, and the one its classes' rows cite); else None."""
    swallower = next((c for c in ctx.page_chunks if c.is_quarantined), None)
    if swallower != chunk or not ctx.page_text:
        return None
    return {f for c in ctx.page_chunks for f in text_forms(c.text)}


def _page_located(label: str, g: _Gate) -> bool:
    """On NO chunk of the page, printed on the page, and placed: printed exactly once as whole runs.
    The placement is the locality (ruling 1); printed alone is never enough."""
    if g.geo is None or g.elsewhere is None or on_text(label, g.elsewhere):
        return False
    if not on_text(label, text_forms(g.ctx.page_text)):
        return False
    return label in place_labels(g.geo.page, [label], g.geo.wrap).boxes


def _verdict(label: str, g: _Gate) -> tuple[str | None, str | None]:
    """(why the label is not verified or None, how it verified: None on the chunk's text, wrapped,
    or page_located). Page text is tried only when the chunk check says not_in_chunk."""
    if on_text(label, g.page):
        return None, None
    geo = g.geo
    why = wrapped_reason(geo.page if geo else None, label, g.chunk.text, geo.wrap if geo else None)
    if why is None:
        return None, _WRAPPED
    if why == NOT_IN_CHUNK and _page_located(label, g):
        return None, PAGE_LOCATED
    return why, None


def _class_rows(
    c: ReadClass, hd: _Head, g: _Gate, head: LevelChoice
) -> tuple[list[SectionRow], list[Unverified], str | None]:
    """(rows, unverified, how the label verified: None on the chunk, wrapped or page_located)."""
    bad: list[Unverified] = []
    why, by = _verdict(c.label, g)
    if why is not None:
        return [], [Unverified("class", c.label, why)], None
    lines = _lines_for(hd, g)
    if not lines:  # printed (so counted), but no line to make a row under
        return [], [Unverified("class", c.label, NO_LINE)], by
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
                by if by == PAGE_LOCATED else None,
            )
            for lob, how in lines
        ],
        bad,
        by,
    )


def _printed_class(c: ReadClass, g: _Gate) -> tuple[str, str | None] | None:
    """(label, status) when the label is verified; the status only when verified in the label's row.
    A throwaway list: the rows' own checks (and their counts) are `_class_rows`'s, unchanged."""
    if _verdict(c.label, g)[0] is not None:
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


def _gate(
    chunk: IncomingChunk, table: dict[Key, LevelRow], ctx: Context, geo: PageGeometry | None
) -> _Gate:
    if chunk.page_start is None:
        raise ValueError("a chunk with no page cannot be cited (invariant 11)")
    page = text_forms(chunk.text)
    return _Gate(chunk, page, table, ctx, geo, chunk.page_start, _elsewhere(chunk, ctx))


def _located(sections: Sequence[ReadSection], g: _Gate) -> tuple[str, ...]:
    """The class labels this chunk verified on the PAGE text (placed), once each, in reading order."""
    labels = (c.label for s in sections for c in s.classes)
    return tuple(dict.fromkeys(x for x in labels if _verdict(x, g)[1] == PAGE_LOCATED))


def rows_from_reading(
    reading: SectionsReading,
    chunk: IncomingChunk,
    table: dict[Key, LevelRow],
    ctx: Context,
    geo: PageGeometry | None,
) -> SectionDrafts:
    g = _gate(chunk, table, ctx, geo)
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
            r, b, by = _class_rows(c, hd, g, head)
            rows += r
            bad += b
            wrapped += [f"class:{c.label}"] * (by == _WRAPPED)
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
        page_located=_located(sections, g),
    )
