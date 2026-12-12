"""Write the legend entries (level NULL) for documents ingested before ingest wrote them (ADR 0050, W1).

    uv run python -m ops.backfill_legend_entries SOURCE_ID [SOURCE_ID ...]
    uv run python -m ops.backfill_legend_entries --all        # every active GLOBAL source

Re-derives the chunks from the stored bytes (no model call), collects the printed wordings and inserts
them for the source's latest document in one transaction. A repeat inserts nothing. Chunks, rows and
runs are never touched. Runs as the global role, which holds INSERT on the non-level columns.
Exit 1 if any source could not be read.
"""

import argparse
import asyncio
import sys
from uuid import UUID

from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories import documents as docs
from core.db.repositories import legend, runs
from core.db.repositories.sources import fetch_active_global_source_ids, fetch_source
from core.enrichment.legend_collect import collect_legend_candidates
from core.hashing.hashes import raw_hash
from core.ingest import IngestRefused, derive_chunks
from core.models.context import GLOBAL
from core.storage.ports import ObjectStore

NO_DOCUMENT = "no document"  # a source never ingested: nothing to do, not a failure


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.backfill_legend_entries")
    p.add_argument("sources", nargs="*", type=UUID)
    p.add_argument("--all", action="store_true", help="every active GLOBAL source")
    args = p.parse_args(argv)
    if bool(args.sources) == args.all:
        p.error("name the sources, or pass --all, not both and not neither")
    return args


async def backfill_source(
    engine: AsyncEngine, store: ObjectStore, settings: Settings, source_id: UUID
) -> tuple[int, int] | str:
    """(inserted, already present) for the source's latest document, or why it was skipped."""
    async with plain_session(engine) as s:
        source = await fetch_source(s, source_id)
        last = await runs.fetch_last_write(s, source_id)
        latest = await docs.fetch_latest_document(s, source_id)
    if source is None or source.tenant_id != GLOBAL:
        return "not a GLOBAL source"
    if last is None or latest is None:
        return NO_DOCUMENT
    data = await store.get(GLOBAL, last.object_key)
    if raw_hash(data) != latest.raw_hash:  # the stored bytes are not the latest document's
        return "stored bytes are not the latest document"
    try:
        _, analysis, chunks = await derive_chunks(settings, data, "carrier_published")
    except IngestRefused as refused:
        return f"refused: {refused.code}"
    found = collect_legend_candidates(chunks, [m.legend for m in analysis.matrices if m.legend])
    async with plain_session(engine) as s:  # one transaction: all of the document's entries or none
        inserted = await legend.insert_legend_entries(s, latest.document_id, found)
    return inserted, len(found) - inserted


async def run(args: argparse.Namespace) -> bool:
    from core.storage.s3 import S3Store

    settings = get_settings()
    store = S3Store(settings)
    engine = create_engine(settings, DbRole.GLOBAL)
    ok = True
    try:
        async with plain_session(engine) as s:
            ids = args.sources or await fetch_active_global_source_ids(s)
        for sid in ids:
            out = await backfill_source(engine, store, settings, sid)
            ok = ok and (not isinstance(out, str) or out == NO_DOCUMENT)
            print(
                f"{sid} "
                + (out if isinstance(out, str) else f"inserted {out[0]}, present {out[1]}")
            )
    finally:
        await engine.dispose()
    return ok


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
