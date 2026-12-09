"""Ingest the bytes the fetcher stored with `--no-ingest` (owner 2026-12-09). Nothing is fetched here:
each run starts from the key the attempt recorded. One carrier at a time, each carrier's runs waited
for and printed before the next, and one carrier's failure never stops the others.

    uv run python -m ops.ingest_stored --carrier QBE --carrier AXIS [--dry-run]

An operator names the carriers (there is no "all"). Needs the queue's Redis: run it where the worker
runs. Exit 1 if any run ended other than `ok` or `noop`. Check the ops view afterwards.
"""

import argparse
import asyncio
import sys
import time
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings

from core.config.settings import DbRole, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.crawl import fetch_stored_unrun
from core.db.repositories.runs import fetch_run_outcomes
from core.ingest_trigger import start_run_from_key
from core.models.runs import Queue, TriggerError
from ops.batch_signals import print_signals

POLL_SECONDS = 10


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--carrier", action="append", required=True)
    p.add_argument("--wait", type=int, default=1800, help="seconds to wait for one carrier's runs")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


async def _wait(
    engine: AsyncEngine, ids: list[UUID], seconds: int
) -> dict[UUID, tuple[str, str | None]]:
    deadline = time.monotonic() + seconds
    while True:
        async with plain_session(engine) as s:
            out = await fetch_run_outcomes(s, ids)
        if all(o != "pending" for o, _ in out.values()) or time.monotonic() > deadline:
            return out
        await asyncio.sleep(POLL_SECONDS)


async def run(args: argparse.Namespace) -> bool:
    settings = get_settings()
    engine = create_engine(settings, DbRole.GLOBAL)
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_queue_url))

    async def enqueue(run_id: UUID, queue: Queue) -> None:
        if not await pool.enqueue_job("ingest_job", str(run_id), _queue_name=queue.value):
            raise RuntimeError("not queued")

    ok = True
    try:
        for carrier in args.carrier:
            async with plain_session(engine) as s:
                todo = await fetch_stored_unrun(s, carrier)
            print(f"== {carrier}: {len(todo)} stored, not ingested")
            if args.dry_run:
                continue
            started: list[UUID] = []
            for sid, key in todo:
                try:
                    started.append((await start_run_from_key(engine, enqueue, sid, key)).run_id)
                except TriggerError as refused:
                    ok = False
                    print(f"  {sid} refused: {refused.code}")
            for rid, (outcome, reason) in (await _wait(engine, started, args.wait)).items():
                print(f"  {rid} {outcome} {reason or ''}".rstrip())
                ok = ok and outcome in ("ok", "noop")
    finally:
        await pool.aclose()
        await print_signals(engine, settings.rows_fell_ratio)
        await engine.dispose()
    return ok


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
