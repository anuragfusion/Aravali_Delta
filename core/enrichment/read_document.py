"""Shadow read of a whole document: both page reads on EVERY page, values returned, nothing written.

No route or skip gate: a page with no PNG is read from its text. A failed call makes that page unread
for that reader and is listed with its reason, never given empty rows or a guessed reading; the other
pages go on. The model gives no level: levels come only through `rows_from_reading` and the table
(empty by default, so every level stays unknown). One call per (page, reader): no retry, no fallback.
"""

import asyncio
import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from core.chunking import legend_schema, sections_schema
from core.chunking.read_page import PageRead, llm_read_legend, llm_read_page
from core.chunking.vision import Extractor, reading_order_text
from core.enrichment.legend_candidates import (
    LegendCandidate,
    candidates_from_reading,
    heading_candidates,
    lob_candidates,
)
from core.enrichment.reader_version import reader_version
from core.enrichment.sections_rows import (
    Context,
    PageGeometry,
    SectionDrafts,
    rows_from_reading,
)
from core.models.blocks import Page, ParsedDocument
from core.models.context import CallScope
from core.models.ingest import IncomingChunk

_ITEMS = tuple(
    f"unverified_{k}" for k in ("class", "condition", "heading", "status", "row_condition")
)
_EMPTY: Mapping[tuple[str | None, str], Any] = MappingProxyType({})  # values are LevelRow


@dataclass(frozen=True)
class ReadConfig:
    scope: CallScope
    alias: str  # the extract alias in force: for reader_version only
    ctx: Context
    table: Mapping[tuple[str | None, str], Any] = field(default=_EMPTY)  # empty: levels unknown
    row_tol: float | None = None  # None: no geometry (fail closed)
    concurrency: int | None = None  # None: one page at a time
    sections_version: str = sections_schema.PROMPT_VERSION  # which sections prompt (v2 default)


@dataclass(frozen=True)
class DocumentRead:
    rows: tuple[tuple[IncomingChunk, SectionDrafts], ...]
    legend: tuple[LegendCandidate, ...]
    unread_pages: tuple[int, ...]
    failures: Mapping[int, tuple[str, ...]]
    counts: Mapping[str, int]
    reader_version: str


@dataclass(frozen=True)
class _PageOut:
    rows: tuple[tuple[IncomingChunk, SectionDrafts], ...]
    legend: tuple[LegendCandidate, ...]
    failures: tuple[str, ...]
    counts: Mapping[str, int]


async def _pair(
    gateway: Extractor, page: Page, png: bytes | None, cfg: ReadConfig, sem: asyncio.Semaphore
) -> tuple[PageRead[sections_schema.SectionsReading], PageRead[legend_schema.LegendReading]]:
    scope = cfg.scope
    async with sem:
        return (
            await llm_read_page(gateway, page, png, scope, cfg.sections_version),
            await llm_read_legend(gateway, page, png, scope),
        )


def _unverified_for_page(drafts: Sequence[SectionDrafts]) -> set[tuple[str, str]]:
    """Unverified for the page only if EVERY chunk on it failed to verify the item."""
    sets = [{(u.kind, u.text) for u in d.unverified} for d in drafts]
    return set.intersection(*sets) if sets else set()


def _lob_counts(
    reading: sections_schema.SectionsReading, drafts: Sequence[SectionDrafts]
) -> dict[str, int]:
    """Per section: named (verified by some chunk), null (the model gave none) or unverified (no
    chunk verified it). The same 'no chunk verified it' rule as the other items."""
    ok = {t for d in drafts for t in d.lobs}
    said = [s.line_of_business for s in reading.sections if s.line_of_business is not None]
    named = sum(t in ok for t in said)
    return {
        "lob_named": named,
        "lob_null": len(reading.sections) - len(said),
        "lob_unverified": len(said) - named,
    }


def _assemble(
    page: Page,
    pair: tuple[PageRead[sections_schema.SectionsReading], PageRead[legend_schema.LegendReading]],
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
) -> _PageOut:
    sec, leg = pair
    fails = tuple(f"{k}:{r.failure}" for k, r in (("sections", sec), ("legend", leg)) if r.failure)
    geo = PageGeometry(page, cfg.row_tol)  # row_tol None: no status in-row, headings still measured
    ctx = dataclasses.replace(cfg.ctx, page_text=reading_order_text(page))  # page-local checks
    rows: list[tuple[IncomingChunk, SectionDrafts]] = []
    counts = dict.fromkeys(_ITEMS, 0)
    if sec.reading is not None:
        rows = [(c, rows_from_reading(sec.reading, c, dict(cfg.table), ctx, geo)) for c in chunks]
        counts["headings_null"] = sum(s.heading is None for s in sec.reading.sections)
        counts["dropped_blank"] = sec.reading.dropped_blank
        for kind, _ in _unverified_for_page([d for _, d in rows]):
            if f"unverified_{kind}" in counts:
                counts[f"unverified_{kind}"] += 1
        counts.update(_lob_counts(sec.reading, [d for _, d in rows]))
    heads = tuple(dict.fromkeys(h for _, d in rows for h in d.headings))
    lobs = tuple(dict.fromkeys(t for _, d in rows for t in d.lobs))
    cands = heading_candidates(SectionDrafts(headings=heads), page.number)
    cands += lob_candidates(SectionDrafts(lobs=lobs), page.number)
    if leg.reading is not None:
        ld = candidates_from_reading(leg.reading, reading_order_text(page), page.number)
        cands = ld.entries + cands
        counts["dropped_blank"] = counts.get("dropped_blank", 0) + ld.dropped_blank
        counts["legend_entries"] = len(ld.entries)
        counts["legend_unverified"] = len(ld.unverified)
    return _PageOut(tuple(rows), cands, fails, counts)


async def read_document(
    gateway: Extractor,
    doc: ParsedDocument,
    pngs: Mapping[int, bytes] | None,
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
) -> DocumentRead:
    sem = asyncio.Semaphore(cfg.concurrency or 1)
    pairs = await asyncio.gather(
        *(_pair(gateway, p, (pngs or {}).get(p.number), cfg, sem) for p in doc.pages)
    )
    outs = [
        _assemble(p, pr, [c for c in chunks if c.page_start == p.number], cfg)
        for p, pr in zip(doc.pages, pairs, strict=True)
    ]
    total: dict[str, int] = {
        "pages_total": len(outs),
        "pages_unread": sum(bool(o.failures) for o in outs),
    }
    for o in outs:
        for k, v in o.counts.items():
            total[k] = total.get(k, 0) + v
    failures = {p.number: o.failures for p, o in zip(doc.pages, outs, strict=True) if o.failures}
    system = sections_schema.PROMPTS[cfg.sections_version] + "\0" + legend_schema.SYSTEM
    version = reader_version(system, cfg.alias)
    return DocumentRead(
        tuple(r for o in outs for r in o.rows),
        tuple(c for o in outs for c in o.legend),
        tuple(failures),
        failures,
        total,
        version,
    )
