"""Shadow read of one stored document with the two page readers (W3).

    uv run python -m ops.read_document DOCUMENT_ID [--alias ALIAS] [--dry-run]

Stores ONLY the legend candidates the readers produced, level NULL (a person sets a level later with
ops.confirm_legend). Writes no chunk, no appetite row, nothing else. Prints counts, never page or
chunk text. Exit 0: every page read by both readers. 2: some page unread (the read pages' entries are
still stored). 1: usage or other error.
"""

import argparse
import asyncio
import sys
from uuid import UUID

import httpx

import core.ingest as ingest_mod
from core.chunking.parse import render_pages
from core.chunking.vision import Extractor
from core.config.settings import DbRole, Settings, TaskConfig, get_settings
from core.config.tasks import Task
from core.db import create_engine, plain_session
from core.db.repositories.documents import fetch_document_source
from core.db.repositories.legend import insert_legend_entries
from core.db.repositories.reference import fetch_carrier_name
from core.db.repositories.runs import fetch_last_write
from core.db.repositories.sources import fetch_source
from core.enrichment.read_document import ReadConfig, read_document
from core.enrichment.sections_rows import Context
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store

GLOBAL = "GLOBAL"


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.read_document")
    p.add_argument("document_id", type=UUID)
    p.add_argument("--alias", help="read with this extract alias instead of the configured one")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


async def run(
    args: argparse.Namespace, gateway: Extractor, store: ObjectStore, settings: Settings
) -> int:
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        async with plain_session(engine) as s:
            source_id = await fetch_document_source(s, args.document_id)
            source = None if source_id is None else await fetch_source(s, source_id)
            last = None if source is None else await fetch_last_write(s, source.source_id)
            carrier = (
                await fetch_carrier_name(s, source.carrier_id)
                if source and source.carrier_id
                else None
            )
        if source is None or last is None:
            print("no such document, or its source has no stored object")
            return 1
        data = await store.get(source.tenant_id, last.object_key)
        # the one path ingest uses: parse, tables, chunks (no model, no write)
        doc, _, chunks = await ingest_mod.derive_chunks(settings, data, "carrier_published")
        pngs = render_pages(data, [p.number for p in doc.pages])
        alias = args.alias or settings.task_models[Task.EXTRACT].alias
        cfg = ReadConfig(
            CallScope(GLOBAL, str(uuid7())), alias, Context(carrier, ()),
            row_tol=settings.status_row_tol_points, concurrency=settings.reader_concurrency,
        )  # fmt: skip
        out = await read_document(gateway, doc, pngs, chunks, cfg)
        print(f"reader_version: {out.reader_version}\ncounts: {dict(out.counts)}")
        print(f"failures: {dict(out.failures)}\nunread_pages: {list(out.unread_pages)}")
        print(f"legend_entries: {len(out.legend)}")
        if not args.dry_run:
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

    async def sink(_: SpendRecord) -> None:  # shadow: no spend row is written
        return None

    async with httpx.AsyncClient() as http:
        return await run(args, LlmGateway(settings, http, sink), S3Store(settings), settings)


def main() -> None:
    try:
        code = asyncio.run(_main(parse(sys.argv[1:]), get_settings()))
    except Exception as exc:  # usage or environment: one line, exit 1
        print(f"error: {type(exc).__name__}")
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
