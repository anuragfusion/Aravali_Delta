"""Shadow read of a whole document: both page reads on EVERY page, values returned, nothing written.

No route or skip gate: a page with no PNG is read from its text. A failed call makes that page unread
for that reader and is listed with its reason, never given empty rows or a guessed reading; the other
pages go on. The model gives no level: levels come only through `rows_from_reading` and the table
(empty by default, so every level stays unknown). One call per (page, reader): no retry, no fallback.
A third half, `tables` (ADR 0058), is read only when `ReadConfig.tables` is on, under its own key.
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel

from core.chunking import legend_schema, sections_schema, tables_schema
from core.chunking.read_page import PageRead, _read, llm_read_legend, llm_read_page
from core.chunking.vision import Extractor, reading_order_text
from core.config.settings import WrapGeometry
from core.enrichment.grid_rows import CellConfig
from core.enrichment.legend_candidates import (
    LegendCandidate,
    candidates_from_reading,
    heading_candidates,
    lob_candidates,
)
from core.enrichment.levels import LevelRow
from core.enrichment.reader_version import reader_version
from core.enrichment.sections_rows import (
    Context,
    PageGeometry,
    SectionDrafts,
    page_context,
    rows_from_reading,
)
from core.models.blocks import Page, ParsedDocument
from core.models.context import CallScope
from core.models.ingest import IncomingChunk

_ITEMS = tuple(
    f"unverified_{k}" for k in ("class", "condition", "heading", "status", "row_condition")
)
_WRAPPED = {"class": "classes_wrapped", "heading": "headings_wrapped"}
_EMPTY: Mapping[str, LevelRow] = MappingProxyType({})
_EMPTY_STORED: Mapping[tuple[int, str], Mapping[str, Any]] = MappingProxyType({})


@dataclass(frozen=True)
class ReadConfig:
    scope: CallScope
    alias: str  # the extract alias in force: for reader_version only
    ctx: Context
    table: Mapping[str, LevelRow] = field(default=_EMPTY)  # wording -> row; empty: levels unknown
    row_tol: float | None = None  # None: no geometry (fail closed)
    concurrency: int | None = None  # None: one page at a time
    sections_version: str = sections_schema.PROMPT_VERSION  # which sections prompt (v2 default)
    wrap: WrapGeometry | None = None  # None: a wrapped label is never proved by geometry
    cells: CellConfig | None = None  # None: no grid step in the reader run (ADR 0055 B6)
    # the model behind the alias, for reader_version only; "" keeps an old version
    model_tag: str = ""
    attempts: int = 1  # model calls per half; a failed off_schema or gateway half is asked again
    tables: bool = (
        False  # ADR 0058: the third half; its own key (tables_version_for), never version_for
    )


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


PagePair = tuple[PageRead[sections_schema.SectionsReading], PageRead[legend_schema.LegendReading]]


KINDS = ("sections", "legend")
_SCHEMAS: Mapping[str, type[BaseModel]] = MappingProxyType(
    {"sections": sections_schema.SectionsReading, "legend": legend_schema.LegendReading}
)
Stored = Mapping[tuple[int, str], Mapping[str, Any]]  # (page, reader) -> a saved half (ADR 0051)
TABLES = "tables"  # the third half (ADR 0058): read only when ReadConfig.tables is on


def kinds_for(cfg: ReadConfig) -> tuple[str, ...]:
    return (*KINDS, TABLES) if cfg.tables else KINDS


RETRYABLE = ("off_schema", "gateway")  # truncated and rejected would fail the same way again


async def _read_half(
    gateway: Extractor, page: Page, png: bytes | None, cfg: ReadConfig, kind: str
) -> PageRead[Any]:
    """One call, and while it failed in a way that may work next time, up to `cfg.attempts` calls."""
    for attempt in range(1, max(1, cfg.attempts) + 1):
        got: PageRead[Any]
        if kind == "sections":
            got = await llm_read_page(gateway, page, png, cfg.scope, cfg.sections_version)
        elif kind == TABLES:
            prompt = (
                tables_schema.SYSTEM,
                tables_schema.PROMPT_VERSION,
                tables_schema.TablesReading,
            )
            got = await _read(gateway, reading_order_text(page), png, cfg.scope, prompt)
        else:
            got = await llm_read_legend(gateway, page, png, cfg.scope)
        if got.failure not in RETRYABLE or attempt >= cfg.attempts:
            return replace(got, attempts=attempt)
    raise AssertionError("unreachable")  # pragma: no cover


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
    pair: PagePair,
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
) -> _PageOut:
    sec, leg = pair
    fails = tuple(f"{k}:{r.failure}" for k, r in (("sections", sec), ("legend", leg)) if r.failure)
    geo = PageGeometry(
        page, cfg.row_tol, cfg.wrap
    )  # row_tol None: no status in-row, headings still measured
    ctx = page_context(cfg.ctx, page, chunks)  # page-local checks
    rows: list[tuple[IncomingChunk, SectionDrafts]] = []
    counts = dict.fromkeys(_ITEMS, 0) | {"classes_wrapped": 0, "headings_wrapped": 0}
    counts["classes_verified_on_page"] = 0
    counts["reads_retried"] = int(sec.attempts > 1) + int(leg.attempts > 1)
    if sec.reading is not None:
        rows = [(c, rows_from_reading(sec.reading, c, dict(cfg.table), ctx, geo)) for c in chunks]
        counts["headings_null"] = sum(s.heading is None for s in sec.reading.sections)
        counts["dropped_blank"] = sec.reading.dropped_blank
        for kind, _ in _unverified_for_page([d for _, d in rows]):
            if f"unverified_{kind}" in counts:
                counts[f"unverified_{kind}"] += 1
        for item in {w for _, d in rows for w in d.wrapped}:  # once per page, as the other counts
            counts[_WRAPPED[item.split(":", 1)[0]]] += 1
        counts.update(_lob_counts(sec.reading, [d for _, d in rows]))
        counts["classes_verified_on_page"] = len({x for _, d in rows for x in d.page_located})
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


async def read_missing(
    gateway: Extractor,
    doc: ParsedDocument,
    pngs: Mapping[int, bytes] | None,
    cfg: ReadConfig,
    stored: Stored,
) -> tuple[dict[int, PagePair], dict[tuple[int, str], dict[str, Any]]]:
    """Both halves of every page, by page number, and the NEW halves to store. A stored half makes no
    model call. A failed half is never returned for storing: it is read again next crawl (ADR 0051)."""
    sem = asyncio.Semaphore(cfg.concurrency or 1)

    async def pair(page: Page) -> PagePair:
        """A stored half is loaded, never read again; only a missing half calls the model."""
        n, png = page.number, (pngs or {}).get(page.number)
        halves: dict[str, PageRead[Any]] = {
            k: _load_half(stored[(n, k)], _SCHEMAS[k]) for k in KINDS if (n, k) in stored
        }
        if len(halves) < len(KINDS):
            async with sem:
                for k in KINDS:
                    if k not in halves:
                        halves[k] = await _read_half(gateway, page, png, cfg, k)
        return (halves["sections"], halves["legend"])

    got = await asyncio.gather(*(pair(p) for p in doc.pages))
    pairs = {p.number: pr for p, pr in zip(doc.pages, got, strict=True)}
    new = {
        (n, k): _save_half(r)
        for n, pr in pairs.items()
        for k, r in zip(KINDS, pr, strict=True)
        if (n, k) not in stored and r.reading is not None and r.failure is None
    }
    return pairs, new


async def read_pages(
    gateway: Extractor, doc: ParsedDocument, pngs: Mapping[int, bytes] | None, cfg: ReadConfig
) -> dict[int, PagePair]:
    """The model calls only: both reads of every page, by page number."""
    return (await read_missing(gateway, doc, pngs, cfg, _EMPTY_STORED))[0]


def _save_half(r: PageRead[Any]) -> dict[str, Any]:
    # the validated reply as the model gave it, BEFORE cleaned()
    reading = None if r.reading is None else r.reading.model_dump()
    return {"reading": reading, "failure": r.failure, "prompt_version": r.prompt_version}


def _load_half[R: BaseModel](d: Mapping[str, Any], schema: type[R]) -> PageRead[R]:
    raw = d["reading"]
    reading = None if raw is None else schema.model_validate(raw)
    return PageRead(reading, d["failure"], d["prompt_version"])


def save_pair(pair: PagePair) -> dict[str, Any]:
    return {"sections": _save_half(pair[0]), "legend": _save_half(pair[1])}


def load_pair(d: Mapping[str, Any]) -> PagePair:
    return (
        _load_half(d["sections"], sections_schema.SectionsReading),
        _load_half(d["legend"], legend_schema.LegendReading),
    )


def version_for(cfg: ReadConfig) -> str:
    """Pure: both prompts, the alias and the model tag. The key a stored reply is kept under (ADR 0051)."""
    system = sections_schema.PROMPTS[cfg.sections_version] + "\0" + legend_schema.SYSTEM
    return reader_version(system, f"{cfg.alias}|{cfg.model_tag}" if cfg.model_tag else cfg.alias)


def tables_version_for(cfg: ReadConfig) -> str:
    """Pure: the tables prompt, the alias and the model tag. The tables half's OWN key (ADR 0058 D4):
    a change here never makes a stored sections or legend reply stale."""
    return reader_version(
        tables_schema.SYSTEM, f"{cfg.alias}|{cfg.model_tag}" if cfg.model_tag else cfg.alias
    )


def versions_for(cfg: ReadConfig) -> dict[str, str]:
    """Which key each half read under this config is stored under."""
    out = dict.fromkeys(KINDS, version_for(cfg))
    return out | ({TABLES: tables_version_for(cfg)} if cfg.tables else {})


async def read_missing_tables(
    gateway: Extractor,
    doc: ParsedDocument,
    pngs: Mapping[int, bytes] | None,
    cfg: ReadConfig,
    stored: Stored,
) -> tuple[dict[int, PageRead[Any]], dict[tuple[int, str], dict[str, Any]]]:
    """The tables half of EVERY page (D3), and the NEW halves to store, as `read_missing` does the
    other two: a stored half makes no call, a failed one is never stored and is read again next time."""
    sem = asyncio.Semaphore(cfg.concurrency or 1)
    schema = tables_schema.TablesReading

    async def one(page: Page) -> PageRead[Any]:
        if (page.number, TABLES) in stored:
            return _load_half(stored[(page.number, TABLES)], schema)
        async with sem:
            return await _read_half(gateway, page, (pngs or {}).get(page.number), cfg, TABLES)

    reads = await asyncio.gather(*map(one, doc.pages))
    got = {p.number: r for p, r in zip(doc.pages, reads, strict=True)}
    new = {
        (n, TABLES): _save_half(r)
        for n, r in got.items()
        if (n, TABLES) not in stored and r.reading is not None and r.failure is None
    }
    return got, new


def derive(
    doc: ParsedDocument,
    pairs: Mapping[int, PagePair],
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
) -> DocumentRead:
    """Pure: no model, no IO. Rows, legend and counts from already-read pages."""
    outs = [
        _assemble(p, pairs[p.number], [c for c in chunks if c.page_start == p.number], cfg)
        for p in doc.pages
    ]
    total: dict[str, int] = {
        "pages_total": len(outs),
        "pages_unread": sum(bool(o.failures) for o in outs),
    }
    for o in outs:
        for k, v in o.counts.items():
            total[k] = total.get(k, 0) + v
    failures = {p.number: o.failures for p, o in zip(doc.pages, outs, strict=True) if o.failures}
    return DocumentRead(
        tuple(r for o in outs for r in o.rows),
        tuple(c for o in outs for c in o.legend),
        tuple(failures),
        failures,
        total,
        version_for(cfg),
    )


async def read_document(
    gateway: Extractor,
    doc: ParsedDocument,
    pngs: Mapping[int, bytes] | None,
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
) -> DocumentRead:
    return derive(doc, await read_pages(gateway, doc, pngs, cfg), chunks, cfg)
