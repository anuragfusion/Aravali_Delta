"""DEV ONLY: retire the duplicate GLOBAL sources made by re-ingesting one PDF under URL fragments.

    ARAVALI_ENV=dev uv run python -m ops.cleanup_dev_duplicates --dry-run    # the plan, touches nothing
    ARAVALI_ENV=dev uv run python -m ops.cleanup_dev_duplicates              # one transaction

For each (carrier, URL without its fragment) the source whose last `ok` run is newest is kept. Every
other one is disabled, its live chunks are retired (no delete: invariants 4 and 5; their vectors, a rebuildable projection,
are removed first, as the ingest does), its open runs are
closed `error: closed_by_cleanup`, the carrier's GLOBAL corpus epoch moves, and each source gets an
`audit_log` row. Quarantined chunks are left as they are, except enrichment-failed ones on a disabled
source (nothing retries them): those are retired too (`_retire_orphans`).

This retires chunks WITHOUT two confirming crawls. That is an operator's decision on dev data, never
a crawl's, and it is why the script refuses to run anywhere but a local dev database: `ARAVALI_ENV`
must be exactly `dev` (the settings default of "dev" is not proof), the host must be local and the
database must be the dev one, checked again on the open connection before anything is written. A
production retirement of a duplicate needs a reviewed path (docs/verify.md).
"""

import argparse
import asyncio
import os
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.documents import touch_supersede_document
from core.db.repositories.ledger import touch_corpus_epoch, touch_retire
from core.db.repositories.release import insert_audit
from core.db.repositories.runs import touch_run_error
from core.db.repositories.vectors import delete_vectors

DEV_HOSTS = {"localhost", "127.0.0.1", "postgres"}  # postgres: the compose service name
DEV_DB = re.compile(r"^aravali(_dev)?$")
ACTOR = "ops.cleanup_dev_duplicates"

_PLAN = """
WITH s AS (
  SELECT s.source_id, s.carrier_id, k.name AS carrier, s.url, split_part(s.url, '#', 1) AS base,
         (SELECT max(r.created_at) FROM ingestion_runs r
           WHERE r.source_id = s.source_id AND r.outcome = 'ok') AS last_ok
  FROM sources_registry s LEFT JOIN carriers k ON k.carrier_id = s.carrier_id
  WHERE s.tenant_id = 'GLOBAL' AND s.url IS NOT NULL AND s.status <> 'disabled'
)
SELECT *, row_number() OVER (PARTITION BY carrier_id, base
                             ORDER BY last_ok DESC NULLS LAST, source_id DESC) AS rank,
       count(*) OVER (PARTITION BY carrier_id, base) AS copies,
       (SELECT count(*) FROM chunk_ledger c WHERE c.source_id = s.source_id AND c.state = 'live') AS live,
       (SELECT count(*) FROM ingestion_runs r WHERE r.source_id = s.source_id
         AND r.outcome = 'pending' AND r.finished_at IS NULL) AS open_runs
FROM s ORDER BY carrier, base, rank
"""


_TWINS = """
SELECT d.document_id AS old, twin.document_id AS new
FROM documents d JOIN sources_registry s ON s.source_id = d.source_id AND s.status = 'disabled'
JOIN LATERAL (
  SELECT t.document_id FROM documents t JOIN sources_registry ts ON ts.source_id = t.source_id
  WHERE t.tenant_id = d.tenant_id AND t.raw_hash = d.raw_hash AND t.superseded_by IS NULL
    AND ts.status <> 'disabled' ORDER BY t.document_id LIMIT 1
) twin ON true
WHERE d.tenant_id = 'GLOBAL' AND d.superseded_by IS NULL
"""


class Refused(SystemExit):
    """Not dev: exit before any connection writes anything."""


def refuse_unless_dev(env: str | None, host: str, db: str) -> None:
    if env != "dev":
        raise Refused(f"refused: ARAVALI_ENV must be exactly 'dev' (got {env!r})")
    if host not in DEV_HOSTS:
        raise Refused(f"refused: database host {host!r} is not local")
    if not DEV_DB.match(db):
        raise Refused(f"refused: database {db!r} is not the dev database")


async def _plan(s: AsyncSession) -> list[dict[str, object]]:
    return [dict(r._mapping) for r in await s.execute(text(_PLAN)) if r.copies > 1]


def _show(rows: list[dict[str, object]]) -> None:
    for r in rows:
        verdict = "KEEP   " if r["rank"] == 1 else "DISABLE"
        file = str(r["url"]).rsplit("/", 1)[-1]
        print(
            f"{verdict} {r['carrier']:<10} {file:<55} live={r['live']:<4} open_runs={r['open_runs']}"
        )
    gone = [r for r in rows if r["rank"] != 1]
    print(f"\nto disable: {len(gone)} sources, retire {sum(int(str(r['live'])) for r in gone)} live chunks,"
          f" close {sum(int(str(r['open_runs'])) for r in gone)} open runs")  # fmt: skip


async def _retire_source(s: AsyncSession, r: dict[str, object], now: datetime) -> None:
    sid = UUID(str(r["source_id"]))
    live = await s.execute(
        text("SELECT chunk_id FROM chunk_ledger WHERE source_id = :s AND state = 'live'"),
        {"s": sid},
    )
    ids = [chunk_id for (chunk_id,) in live.all()]
    await delete_vectors(s, ids)  # the schema's order: the index never outlives `live` (0016)
    for chunk_id in ids:
        await touch_retire(s, chunk_id, now)
    runs = await s.execute(
        text("SELECT run_id FROM ingestion_runs WHERE source_id = :s AND outcome = 'pending'"
             " AND finished_at IS NULL"), {"s": sid},
    )  # fmt: skip
    for (run_id,) in runs.all():
        await touch_run_error(s, run_id, "closed_by_cleanup")
    await s.execute(
        text("UPDATE sources_registry SET status = 'disabled' WHERE source_id = :s"), {"s": sid}
    )
    await touch_corpus_epoch(s, f"GLOBAL:{r['carrier_id'] or '*'}", "GLOBAL")
    detail = {
        "source_id": str(sid),
        "url": r["url"],
        "kept": "newest ok run per URL",
        "live_retired": r["live"],
    }
    await insert_audit(s, "GLOBAL", ACTOR, "dev.duplicate_source.retired", detail)


_ORPHANS = """
SELECT c.chunk_id FROM chunk_ledger c JOIN sources_registry s USING (source_id)
WHERE c.state = 'quarantined' AND c.quarantine_reason LIKE 'enrichment\\_%'
  AND c.enrich_given_up_at IS NULL AND s.status = 'disabled'
"""


async def _retire_orphans(s: AsyncSession, now: datetime) -> int:
    """Enrichment-failed chunks of a DISABLED source: the retry cron skips that source for ever, so they
    only inflate `retry_orphans`. Retired (state and time; the row stays), never deleted. A quarantined
    chunk has no vector. A halted source is NOT touched: a person may still release it."""
    ids = [chunk_id for (chunk_id,) in (await s.execute(text(_ORPHANS))).all()]
    for chunk_id in ids:
        await touch_retire(s, chunk_id, now)
    return len(ids)


async def _supersede_twins(s: AsyncSession) -> None:
    """A disabled source's live document whose exact bytes are live under a kept source IS superseded
    by that copy: one document, one live copy (migration 0029). Nothing is deleted."""
    twins = (await s.execute(text(_TWINS))).all()
    for old, new in twins:
        await touch_supersede_document(s, old, new)
    await insert_audit(
        s, "GLOBAL", ACTOR, "dev.duplicate_document.superseded", {"documents": len(twins)}
    )
    print(f"superseded {len(twins)} documents of disabled sources by their live twin")


async def run(dry: bool) -> None:
    settings = get_settings()
    refuse_unless_dev(os.environ.get("ARAVALI_ENV"), settings.pg_host, settings.pg_db)
    engine = create_engine(settings, DbRole.SERVICE)
    try:
        async with plain_session(engine) as s:
            actual = str(await s.scalar(text("SELECT current_database()")))
            refuse_unless_dev(os.environ.get("ARAVALI_ENV"), settings.pg_host, actual)
            rows = await _plan(s)
            _show(rows)
            if dry:
                twins = (await s.execute(text(_TWINS))).all() if not rows else []
                print(
                    f"documents of disabled sources to supersede by their live twin: {len(twins)}"
                )
                n = len((await s.execute(text(_ORPHANS))).all())
                print(f"enrichment-failed chunks of disabled sources to retire: {n}")
                return
            now = datetime.now(UTC)
            for r in rows:
                if r["rank"] != 1:
                    await _retire_source(s, r, now)
            await _supersede_twins(s)
            print(
                f"retired {await _retire_orphans(s, now)} enrichment-failed chunks of disabled sources"
            )
            print("done: one transaction, committed")
    finally:
        await engine.dispose()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    asyncio.run(run(p.parse_args().dry_run))


if __name__ == "__main__":
    main()
