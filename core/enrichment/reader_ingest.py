"""The page reader in ingest, for SILENT documents only (ADR 0052). No session, no SQL here.

The gate: the setting is on, the document is GLOBAL, and the pattern path gave not one appetite draft
for the whole document. Anything else is left exactly as it was: no model call, no change.

Behind the gate, a stored reply half is loaded and never read again; only a missing half calls the
model (ADR 0051). A verified reader row is written only under the line-of-business code(s) a named
human confirmed for its printed line on THIS document (owner ruling 2026-12-13): one row per code, and
no confirmed code means no row (counted, never guessed). The level stays unknown: the table is empty.
The rows sit on their section's chunk (ADR 0053); the prose chunks come back exactly as they went in.
"""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from core.chunking.chunk import ChunkConfig, _chunk, _slug
from core.chunking.parse import render_within
from core.chunking.sections_schema import ReadSection, SectionsReading
from core.chunking.vision import Extractor, norm
from core.config.settings import Settings
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.read_document import (
    KINDS,
    PagePair,
    ReadConfig,
    Stored,
    derive,
    read_missing,
)
from core.enrichment.sections_rows import (
    PageGeometry,
    SectionDrafts,
    SectionRow,
    page_context,
    rows_from_reading,
)
from core.hashing.normalise import normalise
from core.models.appetite import AppetiteDraft
from core.models.blocks import ParsedDocument
from core.models.context import GLOBAL
from core.models.ingest import IncomingChunk

EXTRACTOR = "reader"
# ponytail: a prose heading printed literally "Reader section" would share the prefix; only
# re-enrich's pre-check reads it, and a clash there refuses (content_differs), never mis-writes
SECTION_PATH = "Reader section"
# How section chunks are built from a reply (ADR 0053). The run's reader version is the replies' key
# plus this: a change here is a new reader version for invariant 3 (a re-baseline may run on the same
# bytes) WITHOUT a new reply key (the stored replies are still reused, no model call).
# s2 (ADR 0055 B5): a class swallowed by a quarantined chunk may verify on the page, placed.
SECTIONS_VERSION = "s2"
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
    sections: tuple[IncomingChunk, ...] = ()  # one per reader section with a verified class (0053)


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


def is_section_slot(slot_key: str) -> bool:
    return slot_key.startswith(f"{SECTION_PATH} > ")


@dataclass(frozen=True)
class _Verified:
    """What some chunk of the page verified for ONE section (the page rule: unverified only if every
    chunk failed it). Strings are the model's, kept only once the code found them on the page."""

    heading: str | None
    line: str | None
    classes: tuple[tuple[str, str | None], ...]  # (label, printed status or None), section order
    conditions: tuple[str, ...]
    row_conditions: tuple[tuple[str, str], ...]  # (the VERIFIED class label, text)
    rows: tuple[SectionRow, ...]


def _key(label: str) -> str:
    return norm(normalise(label))


def _verified(s: ReadSection, drafts: Sequence[SectionDrafts]) -> _Verified:
    status: dict[str, str | None] = {}
    for label, st in (x for d in drafts for x in d.classes):
        status[label] = status.get(label) or st
    classes = tuple(
        dict.fromkeys((c.label, status[c.label]) for c in s.classes if c.label in status)
    )
    conds = {c.text for d in drafts for c in d.conditions}
    label_of = {_key(label): label for label, _ in classes}
    row_conds = {(r.class_label, r.text) for d in drafts for r in d.row_conditions}
    return _Verified(
        s.heading if any(d.headings for d in drafts) else None,
        s.line_of_business if any(d.lobs for d in drafts) else None,
        classes,
        tuple(dict.fromkeys(c.text for c in s.conditions if c.text in conds)),
        tuple(dict.fromkeys(
            (label_of[_key(r.class_label)], r.text) for r in s.row_conditions
            if (r.class_label, r.text) in row_conds and _key(r.class_label) in label_of
        )),
        tuple(dict.fromkeys(r for d in drafts for r in d.rows)),
    )  # fmt: skip


def _text(v: _Verified) -> str:
    """Verified spans and fixed joiners only (newline, ": "): no model-authored string else. A row
    condition prints its text alone: its text is verified on the page, but WHICH class it belongs to
    is the model's pairing, never measured, so the chunk never states it (owner ruling 2026-12-13)."""
    lines = [x for x in (v.heading, v.line) if x]
    lines += [f"{label}: {st}" if st else label for label, st in v.classes]
    lines += [*v.conditions, *(text for _, text in v.row_conditions)]
    return "\n".join(dict.fromkeys(lines))


def _section_chunk(v: _Verified, page: int, authority: str, seen: Counter[str]) -> IncomingChunk:
    """Keyed by page, verified heading and verified line only; a repeat on the page is counted in
    the order the stored reply fixes (ADR 0053)."""
    path = f"{SECTION_PATH} > p{page} > key:{_slug(v.heading or '')} > line:{_slug(v.line or '')}"
    seen[path] += 1
    display = f"{v.heading or v.line or 'Section'} > p{page}"
    c = _chunk((path, f"{path}|{seen[path]}", display), _text(v), "list", ChunkConfig(authority))
    return replace(c, page_start=page)


def section_chunks(
    doc: ParsedDocument,
    pairs: Mapping[int, PagePair],
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
) -> list[tuple[IncomingChunk, tuple[SectionRow, ...]]]:
    """Pure. One `list` chunk per section with a verified class, and that section's verified rows.
    Each section is verified on its own against every chunk of its page, as `derive` does a page."""
    out: list[tuple[IncomingChunk, tuple[SectionRow, ...]]] = []
    seen: Counter[str] = Counter()
    for p in doc.pages:
        reading = pairs[p.number][0].reading
        mine = [c for c in chunks if c.page_start == p.number]
        if reading is None or not mine:
            continue
        geo = PageGeometry(p, cfg.row_tol, cfg.wrap)
        ctx = page_context(cfg.ctx, p, mine)
        for s in reading.cleaned().sections:
            one = SectionsReading(sections=[s])
            v = _verified(s, [rows_from_reading(one, c, dict(cfg.table), ctx, geo) for c in mine])
            if v.classes:
                out.append((_section_chunk(v, p.number, mine[0].authority_type, seen), v.rows))
    return out


def _coded(row: SectionRow, version: str, codes: Codes) -> list[AppetiteDraft]:
    """One draft per confirmed code of the row's own printed line; none without one."""
    if row.lob_source != "section" or row.lob_text is None:
        return []  # ponytail: the run names no line on this path (Context.lobs is empty)
    prov: tuple[tuple[str, str | None], ...] = (
        ("extractor", EXTRACTOR), ("reader_version", version),
        ("level_source", row.level_source), ("review_reason", row.review_reason),
        ("lob_text", row.lob_text),
    ) + ((("level_evidence", row.level_evidence),) if row.level_evidence else ()) + (
        (("verified_on", row.verified_on),) if row.verified_on else ()
    )  # fmt: skip
    found = codes.get((row.draft.page, row.lob_text), ())
    return [replace(row.draft, lob_code=code, reader=prov) for code in found]


def attach_section_rows(
    built: Sequence[tuple[IncomingChunk, tuple[SectionRow, ...]]], version: str, codes: Codes
) -> tuple[tuple[IncomingChunk, ...], dict[str, int]]:
    """Pure. Each section chunk with its own verified rows, coded; and what could not be written."""
    out: list[IncomingChunk] = []
    verified = no_code = written = 0
    for chunk, rows in built:
        drafts: list[AppetiteDraft] = []
        for row in rows:
            got = _coded(row, version, codes)
            verified += 1
            no_code += not got
            drafts += got
        written += len(drafts)
        out.append(replace(chunk, appetite=tuple(drafts)))
    return tuple(out), {"rows_verified": verified, "rows_written": written, "rows_no_code": no_code}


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
    version = f"{read.reader_version}+{SECTIONS_VERSION}"  # the replies' key + the section code
    built = section_chunks(doc, pairs, chunks, cfg)
    sections, counts = attach_section_rows(built, version, given.codes)
    counts = {"pages_unread": read.counts["pages_unread"]} | counts
    return ReaderResult(list(chunks), new, read.legend, counts, version, sections)
