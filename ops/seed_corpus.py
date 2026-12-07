"""Seed the dev corpus: one GLOBAL carrier source and one ingest run per pinned sample PDF.

    uv run python -m ops.fetch_samples          # the files, hash-verified
    uv run python -m ops.seed_corpus            # needs the stack up (make dev) and the object store
    uv run python -m ops.seed_corpus FILE ...   # only these manifest files (by name)

Each file is put in the object store, given a `sources_registry` row (carrier_site, GLOBAL) and a run
row, and the run id is enqueued on the global queue. Authority comes from the run's scope, never from
here; the states come from the documents. A source that already exists is skipped: to redo one, delete
its rows (the corpus is dev data). Carrier country is US for every sample (the owner, 2026-12-03).
The upload route is Phase G; this stands in for it in dev.
"""

import asyncio
import hashlib
import json
import sys
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories import runs
from core.db.repositories.reference import upsert_carrier
from core.db.repositories.sources import upsert_source
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.models.runs import Queue
from core.storage.s3 import S3Store
from ops.fetch_samples import DEST, MANIFEST

COUNTRY = "US"
CARRIERS = {
    "hartford": "The Hartford",
    "amtrust": "AmTrust",
    "biberk": "biBERK",
    "chubb": "Chubb",
    "cna": "CNA",
    "travelers": "Travelers",
}


def carrier_name(file: str) -> str:
    """The Hartford's files sit in hartford/; the others start with their carrier's name."""
    return CARRIERS[file.split("/")[0] if "/" in file else file.split("-")[0]]


async def seed(only: list[str] | None = None) -> list[tuple[str, UUID]]:
    settings = get_settings()
    store = S3Store(settings)
    engine = create_engine(settings, DbRole.SERVICE)
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_queue_url))
    queued: list[tuple[str, UUID]] = []
    try:
        for name, meta in json.loads(MANIFEST.read_text()).items():
            if only and name not in only:
                continue
            data = (DEST / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != meta["sha256"]:
                raise SystemExit(f"{name}: not the pinned file; run ops.fetch_samples")
            key = f"corpus/{name}"
            run_id = uuid7()
            async with plain_session(engine) as s:
                carrier = await upsert_carrier(s, carrier_name(name), COUNTRY)
                source, created = await upsert_source(
                    s, GLOBAL, meta["url"], "carrier_site", carrier
                )
                if created:
                    await store.put(GLOBAL, key, data)
                    await runs.insert_run(
                        s, run_id=run_id, tenant_id=GLOBAL, queue=Queue.GLOBAL, trace_id=uuid7(),
                        source_object_key=key, source_id=source,
                    )  # fmt: skip
            if created:  # the run row is committed before its id is queued
                await pool.enqueue_job("ingest_job", str(run_id), _queue_name=Queue.GLOBAL.value)
                queued.append((name, run_id))
    finally:
        await pool.aclose()
        await engine.dispose()
    return queued


def main() -> None:
    queued = asyncio.run(seed(sys.argv[1:]))
    print(f"queued {len(queued)} ingest runs (others already seeded)")


if __name__ == "__main__":
    main()
