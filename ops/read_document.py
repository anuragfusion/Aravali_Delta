"""Shadow read of one stored document with the two page readers (W3).

    uv run python -m ops.read_document DOCUMENT_ID [--alias ALIAS] [--no-store] [--show-rows]

--no-store: still calls the model and costs money; only skips storing the legend entries.
--show-rows: also print every row and legend candidate (document text; off by default).
Spend is recorded in llm_spend (tenant GLOBAL). Stores ONLY the legend candidates the readers produced, level NULL (a person sets a level later with
ops.confirm_legend). Writes no chunk, no appetite row, nothing else. Prints counts, never page or
chunk text. Exit 0: every page read by both readers. 2: some page unread (the read pages' entries are
still stored). 1: usage or other error.
"""

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

import core.ingest as ingest_mod
from core.chunking.parse import render_within
from core.chunking.sections_schema import PROMPT_VERSION, PROMPTS
from core.chunking.version import versions_for
from core.chunking.vision import Extractor
from core.config.settings import DbRole, Settings, TaskConfig, get_settings
from core.config.tasks import Task
from core.db import create_engine, plain_session
from core.db.repositories.documents import fetch_document_raw_hash, fetch_document_source
from core.db.repositories.legend import insert_legend_entries
from core.db.repositories.reference import fetch_carrier_name
from core.db.repositories.runs import fetch_last_write
from core.db.repositories.sources import fetch_source
from core.db.repositories.spend import insert_spend
from core.enrichment.read_document import ReadConfig, read_document
from core.enrichment.sections_rows import Context
from core.hashing.hashes import raw_hash
from core.llm.client import LlmGateway
from core.models.blocks import ParsedDocument
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.ingest import IncomingChunk
from core.models.spend import SpendRecord
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store
from ops.read_document_report import print_counts, print_parser, print_rows

GLOBAL = "GLOBAL"


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.read_document")
    p.add_argument("document_id", type=UUID)
    p.add_argument("--alias", help="read with this extract alias instead of the configured one")
    p.add_argument(
        "--no-store", action="store_true",
        help="still calls the model and costs money; only skips storing the legend entries",
    )  # fmt: skip
    p.add_argument("--lobs", help="line(s) YOU name for this run, comma-separated (default: none)")
    p.add_argument(
        "--prompt", choices=sorted(PROMPTS), default=PROMPT_VERSION,
        help="which sections prompt to read with (default sections-v2)",
    )  # fmt: skip
    p.add_argument("--show-rows", action="store_true", help="print every row and legend candidate")
    return p.parse_args(argv)


Sink = Callable[[SpendRecord], Awaitable[None]]


def make_sink(engine: AsyncEngine, seen: list[SpendRecord] | None = None) -> Sink:
    """One short transaction per spend record; `seen` collects them for the run's total."""

    async def sink(rec: SpendRecord) -> None:
        async with plain_session(engine) as s:
            await insert_spend(s, rec)
        if seen is not None:
            seen.append(rec)

    return sink


def _lines(given: str | None) -> tuple[str, ...]:
    names = tuple(x.strip() for x in (given or "").split(",") if x.strip())
    return names


@dataclass(frozen=True)
class Loaded:
    doc: ParsedDocument
    chunks: list[IncomingChunk]
    pngs: Mapping[int, bytes]
    carrier: str | None
    parser: str  # derived now
    stored_parser: str  # what the ingest run recorded


def render_for_reader(data: bytes, pages: list[int], settings: Settings) -> dict[int, bytes]:
    """The page images a reader is sent: at the configured dpi (never render_pages' default), shrunk
    only as far as the provider's image limit needs."""
    return render_within(
        data, pages, settings.reader_dpi, settings.reader_image_max_bytes, settings.reader_min_dpi
    )


async def load_document(
    engine: AsyncEngine, store: ObjectStore, settings: Settings, document_id: UUID
) -> Loaded | str:
    """Fetch, hash-check, parse and chunk one document. A str is the reason it is refused."""
    async with plain_session(engine) as s:
        source_id = await fetch_document_source(s, document_id)
        source = None if source_id is None else await fetch_source(s, source_id)
        want_hash = await fetch_document_raw_hash(s, document_id)
        last = None if source is None else await fetch_last_write(s, source.source_id)
        carrier = (
            await fetch_carrier_name(s, source.carrier_id) if source and source.carrier_id else None
        )
    if source is None or last is None:
        return "no such document, or its source has no stored object"
    data = await store.get(source.tenant_id, last.object_key)
    if (got := raw_hash(data)) != want_hash:  # before any parse or model call
        return (
            "refused: the stored bytes are not this document's "
            f"(document {document_id} hash {str(want_hash)[:12]}, bytes hash {got[:12]})"
        )
    # the one path ingest uses: parse, tables, chunks (no model, no write)
    doc, _, chunks = await ingest_mod.derive_chunks(settings, data, "carrier_published")
    pngs = render_for_reader(data, [p.number for p in doc.pages], settings)
    return Loaded(doc, list(chunks), pngs, carrier, versions_for(doc).parser, last.versions.parser)


async def run(
    args: argparse.Namespace, gateway: Extractor, store: ObjectStore, settings: Settings
) -> int:
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        loaded = await load_document(engine, store, settings, args.document_id)
        if isinstance(loaded, str):
            print(loaded)
            return 1
        print_parser(loaded.parser, loaded.stored_parser)
        alias = args.alias or settings.task_models[Task.EXTRACT].alias
        cfg = ReadConfig(
            CallScope(GLOBAL, str(uuid7())), alias, Context(loaded.carrier, _lines(args.lobs)),
            row_tol=settings.status_row_tol_points, concurrency=settings.reader_concurrency,
            wrap=settings.label_wrap,
            sections_version=args.prompt,
        )  # fmt: skip
        out = await read_document(gateway, loaded.doc, loaded.pngs, loaded.chunks, cfg)
        print_counts(out, args.prompt)
        if args.show_rows:
            print_rows(out)
        if not args.no_store:
            async with plain_session(engine) as s:  # one transaction
                new = await insert_legend_entries(s, args.document_id, out.legend)
            print(f"stored: {new} new")
        return 2 if out.unread_pages else 0
    finally:
        await engine.dispose()


async def _main(args: argparse.Namespace, settings: Settings) -> int:
    if args.alias:  # one task, one alias
        tm = {**settings.task_models, Task.EXTRACT: TaskConfig(alias=args.alias)}
        settings = settings.model_copy(update={"task_models": tm})

    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    seen: list[SpendRecord] = []
    try:
        async with httpx.AsyncClient() as http:
            gw = LlmGateway(settings, http, make_sink(engine, seen))
            return await run(args, gw, S3Store(settings), settings)
    finally:
        print(f"spend_rows: {len(seen)}\ncost_usd: {sum((r.cost for r in seen), Decimal(0))}")
        await engine.dispose()


def main() -> None:
    try:
        code = asyncio.run(_main(parse(sys.argv[1:]), get_settings()))
    except Exception as exc:  # usage or environment: one line, exit 1
        print(f"error: {type(exc).__name__}")
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
