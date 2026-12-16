"""Queue entries from STORED page-reader replies, before a document's first read at the live version.

    uv run python -m ops.backfill_reader_entries                 # dry run over every pending source
    uv run python -m ops.backfill_reader_entries SOURCE_ID ...   # dry run for the sources named
    uv run python -m ops.backfill_reader_entries --write         # insert the entries (level NULL)

Why (ADR 0050 addendum). A confirmed entry reaches a row only through a re-baseline, and a re-baseline
under the same versions is refused (invariant 3). So a person must confirm BEFORE the first read at
the live version, and the entries must exist before that read. This writes them, from the replies
already stored: it asks a model nothing (a source with a missing half is skipped and named), calls the
same `llm_read_silent` a run does, and inserts only the entries not already queued. It writes no
chunk, row, run, stored reply or confirmation. A repeat inserts nothing. Dry run unless --write.
Exit 1 if any source could not be read.
"""

import argparse
import asyncio
import sys
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories import documents as docs
from core.db.repositories import legend, runs
from core.db.repositories.reader_replies import fetch_reader_halves
from core.db.repositories.reference import fetch_carrier_name
from core.db.repositories.sources import fetch_reader_source_ids_not_at, fetch_source
from core.enrichment.appetite_rows import pattern_drafts
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.read_document import KINDS, ReadConfig, kinds_for, version_for, versions_for
from core.enrichment.reader_ingest import (
    ReaderGiven,
    Render,
    gate_open,
    llm_read_silent,
    renderer,
    run_version,
)
from core.hashing.hashes import raw_hash
from core.ingest import IngestRefused, derive_chunks
from core.models.blocks import ParsedDocument
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.models.ingest import IncomingChunk
from core.reader_run import read_config_for
from core.storage.ports import ObjectStore

NO_DOCUMENT = "no document"  # a source never ingested: nothing to do, not a failure
EXPECTED_SKIPS = (NO_DOCUMENT, "gate closed", "missing stored replies")  # named, never a failure
Outcome = (
    tuple[int, int, dict[str, int]] | str
)  # (new, already queued, queue size by kind) | skipped
Present = Iterable[tuple[int, str, str | None, str]]  # (page, kind, mark, wording) already queued


class ModelCallRefused(RuntimeError):
    """The backfill read a page it must not: a stored half was missing past the skip."""


class NoModel:
    async def llm_extract_page(self, *args: Any, **kwargs: Any) -> Any:
        raise ModelCallRefused("the entries backfill never asks a model")


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.backfill_reader_entries")
    p.add_argument("sources", nargs="*", type=UUID)
    p.add_argument(
        "--pending", action="store_true", help="sources not yet read at the live version"
    )
    p.add_argument("--write", action="store_true", help="insert; the default is a dry run")
    p.add_argument("--blind", action="store_true",
                   help="read a named source as if switched, without switching it (ADR 0058 T6)")  # fmt: skip
    args = p.parse_args(argv)
    if args.sources and args.pending:
        p.error("name the sources, or pass --pending, not both")
    args.pending = not args.sources
    return args


def missing_pages(
    doc: ParsedDocument, stored: Mapping[tuple[int, str], Any], kinds: Sequence[str] = KINDS
) -> list[int]:
    """Pages with a half missing; the tables half counts only when it is in `kinds` (it is on)."""
    return [p.number for p in doc.pages if any((p.number, k) not in stored for k in kinds)]


async def entries_from_stored(  # noqa: PLR0913  # the reader's own six inputs
    doc: ParsedDocument,
    chunks: Sequence[IncomingChunk],
    cfg: ReadConfig,
    stored: Mapping[tuple[int, str], Any],
    render: Render,
    enabled: bool,
) -> tuple[LegendCandidate, ...] | str:
    """The entries a run would queue, or why this source is skipped. Never reads a page."""
    if not gate_open(GLOBAL, enabled, chunks):
        return "gate closed"
    missing = missing_pages(doc, stored, kinds_for(cfg))
    if missing:
        return f"missing stored replies on pages {missing}"
    res = await llm_read_silent(NoModel(), doc, chunks, cfg, ReaderGiven(dict(stored), {}, render))  # type: ignore[arg-type]
    return res.legend


def new_entries(
    found: Collection[LegendCandidate], present: Present
) -> tuple[LegendCandidate, ...]:
    have = set(present)
    return tuple(c for c in found if (c.page, c.kind, c.mark, c.wording) not in have)


async def apply_entries(
    session: Any, document_id: UUID | str, found: Collection[LegendCandidate], *, write: bool
) -> tuple[int, int]:
    """(new, already queued). One transaction; a dry run reaches no insert."""
    have = [
        (e.page, e.kind, e.mark, e.wording)
        for e in await legend.fetch_legend_entries(session, document_id)
    ]  # type: ignore[arg-type]
    fresh = new_entries(found, have)
    if write and fresh:
        await legend.insert_legend_entries(session, document_id, fresh)  # type: ignore[arg-type]
    return len(fresh), len(found) - len(fresh)


@dataclass(frozen=True)
class Loaded:
    """What a run would read a source's latest document with, before any page is read."""

    document_id: UUID
    carrier: str | None
    doc: ParsedDocument
    chunks: list[
        IncomingChunk
    ]  # after the pattern step: a document with rows keeps the gate closed
    cfg: ReadConfig
    stored: Mapping[tuple[int, str], Any]
    render: Render


async def load_reading(
    engine: AsyncEngine,
    store: ObjectStore,
    settings: Settings,
    source_id: UUID,
    blind: bool = False,
) -> Loaded | str:
    """The latest document as a run would see it, or why the source is skipped. Reads no page.
    `blind` (ADR 0058 T6): read it as if switched, without switching it; nothing is written here."""
    async with plain_session(engine) as s:
        source = await fetch_source(s, source_id)
        last = await runs.fetch_last_write(s, source_id)
        latest = await docs.fetch_latest_document(s, source_id)
        name = (
            await fetch_carrier_name(s, source.carrier_id) if source and source.carrier_id else None
        )
    if source is None or source.tenant_id != GLOBAL:
        return "not a GLOBAL source"
    if last is None or latest is None:
        return NO_DOCUMENT
    data = await store.get(GLOBAL, last.object_key)
    if raw_hash(data) != latest.raw_hash:  # the stored bytes are not the latest document's
        return "stored bytes are not the latest document"
    try:
        doc, _, chunks = await derive_chunks(settings, data, "carrier_published")
    except IngestRefused as refused:
        return f"refused: {refused.code}"
    chunks = pattern_drafts(  # the pattern path first: a document with rows is closed
        chunks, name, switched=source.reader_switched or blind
    )
    cfg = read_config_for(settings, GLOBAL, uuid7(), name)
    async with plain_session(engine) as s:
        stored = await fetch_reader_halves(s, latest.raw_hash, versions_for(cfg))
    return Loaded(latest.document_id, name, doc, chunks, cfg, stored, renderer(data, settings))


async def backfill_source(  # noqa: PLR0913  # blind: ADR 0058 T6
    engine: AsyncEngine,
    store: ObjectStore,
    settings: Settings,
    source_id: UUID,
    *,
    write: bool,
    blind: bool = False,
) -> Outcome:
    got = await load_reading(engine, store, settings, source_id, blind)
    if isinstance(got, str):
        return got
    found = await entries_from_stored(
        got.doc, got.chunks, got.cfg, got.stored, got.render, settings.reader_ingest_enabled
    )
    if isinstance(found, str):
        return found
    async with plain_session(engine) as s:  # one transaction: all of the document's entries or none
        fresh, present = await apply_entries(s, got.document_id, found, write=write)
    return fresh, present, dict(Counter(c.kind for c in found))


async def pending_ids(engine: AsyncEngine, settings: Settings) -> list[UUID]:
    cfg = read_config_for(settings, GLOBAL, uuid7(), None)
    async with plain_session(engine) as s:
        return await fetch_reader_source_ids_not_at(s, run_version(cfg), version_for(cfg))


def line(sid: UUID, out: Outcome, write: bool) -> str:
    if isinstance(out, str):
        return f"{sid} skipped: {out}"
    fresh, present, kinds = out
    verb = "inserted" if write else "would insert"
    return f"{sid} {verb} {fresh}, already queued {present}; queue {dict(sorted(kinds.items()))}"


async def run(args: argparse.Namespace) -> bool:
    from core.storage.s3 import S3Store

    settings = get_settings()
    store = S3Store(settings)
    engine = create_engine(settings, DbRole.GLOBAL)
    ok = True
    try:
        ids = args.sources or await pending_ids(engine, settings)
        print(f"{'WRITE' if args.write else 'DRY RUN'}: {len(ids)} sources")
        for sid in ids:
            out = await backfill_source(
                engine, store, settings, sid, write=args.write, blind=args.blind
            )
            ok = ok and (not isinstance(out, str) or out.startswith(EXPECTED_SKIPS))
            print(line(sid, out, args.write))
    finally:
        await engine.dispose()
    return ok


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
