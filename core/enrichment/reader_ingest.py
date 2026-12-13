"""The page reader in ingest, for SILENT documents only (ADR 0052). No session, no SQL here.

The gate: the setting is on, the document is GLOBAL, and the pattern path gave not one appetite draft
for the whole document. Anything else is left exactly as it was: no model call, no change.

Behind the gate, a stored reply half is loaded and never read again; only a missing half calls the
model (ADR 0051). A verified reader row is written only under the line-of-business code(s) a named
human confirmed for its printed line on THIS document (owner ruling 2026-12-13): one row per code, and
no confirmed code means no row (counted, never guessed). The level stays unknown: the table is empty.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from core.chunking.parse import render_within
from core.chunking.vision import Extractor
from core.config.settings import Settings
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.read_document import KINDS, ReadConfig, Stored, derive, read_missing
from core.enrichment.sections_rows import SectionRow
from core.models.appetite import AppetiteDraft
from core.models.blocks import ParsedDocument
from core.models.context import GLOBAL
from core.models.ingest import IncomingChunk

EXTRACTOR = "reader"
Codes = Mapping[tuple[int, str], tuple[str, ...]]  # (page, printed line) -> confirmed codes
Render = Callable[[list[int]], Awaitable[Mapping[int, bytes]]]


@dataclass(frozen=True)
class ReaderGiven:
    stored: Stored  # (page, reader) -> a saved half, for these bytes under this reader_version
    codes: Codes  # confirmed on THIS document only; never carried from another (ADR 0050)
    render: Render  # page images, asked only for pages with a missing half


@dataclass(frozen=True)
class ReaderResult:
    chunks: list[IncomingChunk]
    new_halves: dict[tuple[int, str], dict[str, Any]]
    legend: tuple[LegendCandidate, ...] = ()
    counts: Mapping[str, int] | None = None  # None: the gate did not open
    reader_version: str | None = None  # None: the gate did not open


def gate_open(tenant_id: str, enabled: bool, chunks: Sequence[IncomingChunk]) -> bool:
    """Silent documents only, until a parity report and the owner decide otherwise (ADR 0052)."""
    return enabled and tenant_id == GLOBAL and not any(c.appetite for c in chunks)


def closed(chunks: Sequence[IncomingChunk]) -> ReaderResult:
    return ReaderResult(list(chunks), {})


def render_for_reader(data: bytes, pages: list[int], settings: Settings) -> dict[int, bytes]:
    """The page images a reader is sent: at the configured dpi (never render_pages' default), shrunk
    only as far as the provider's image limit needs."""
    return render_within(
        data, pages, settings.reader_dpi, settings.reader_image_max_bytes, settings.reader_min_dpi
    )


def renderer(data: bytes, settings: Settings) -> Render:
    async def render(pages: list[int]) -> Mapping[int, bytes]:
        return await asyncio.to_thread(render_for_reader, data, pages, settings)  # blocking

    return render


def _coded(row: SectionRow, version: str, codes: Codes) -> list[AppetiteDraft]:
    """One draft per confirmed code of the row's own printed line; none without one."""
    if row.lob_source != "section" or row.lob_text is None:
        return []  # ponytail: the run names no line on this path (Context.lobs is empty)
    prov: tuple[tuple[str, str | None], ...] = (
        ("extractor", EXTRACTOR), ("reader_version", version),
        ("level_source", row.level_source), ("review_reason", row.review_reason),
        ("lob_text", row.lob_text),
    )  # fmt: skip
    found = codes.get((row.draft.page, row.lob_text), ())
    return [replace(row.draft, lob_code=code, reader=prov) for code in found]


def attach_reader_rows(
    chunks: Sequence[IncomingChunk],
    rows: Sequence[tuple[IncomingChunk, Any]],
    version: str,
    codes: Codes,
) -> tuple[list[IncomingChunk], dict[str, int]]:
    """Pure. The reader's verified rows set on their chunks (by slot), and what could not be written."""
    by_slot: dict[str, list[AppetiteDraft]] = {}
    verified = no_code = 0
    for chunk, drafts in rows:
        for row in drafts.rows:
            got = _coded(row, version, codes)
            verified += 1
            no_code += not got
            by_slot.setdefault(chunk.slot_key, []).extend(got)
    out = [
        replace(c, appetite=tuple(by_slot[c.slot_key])) if by_slot.get(c.slot_key) else c
        for c in chunks
    ]
    written = sum(len(v) for v in by_slot.values())
    return out, {"rows_verified": verified, "rows_written": written, "rows_no_code": no_code}


async def llm_read_silent(
    gateway: Extractor,
    doc: ParsedDocument,
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
    given: ReaderGiven,
) -> ReaderResult:
    """The gate is the caller's (it must not fetch anything for a document it will not read)."""
    missing = [p.number for p in doc.pages if any((p.number, k) not in given.stored for k in KINDS)]
    pngs = await given.render(missing) if missing else {}
    pairs, new = await read_missing(gateway, doc, pngs, cfg, given.stored)
    read = derive(doc, pairs, chunks, cfg)
    out, counts = attach_reader_rows(chunks, read.rows, read.reader_version, given.codes)
    counts = {"pages_unread": read.counts["pages_unread"]} | counts
    return ReaderResult(out, new, read.legend, counts, read.reader_version)
