"""Re-baseline named sources: re-read the bytes already stored for each, under the versions deployed now
(ADR 0040). An operator's explicit action: there is no "all sources" default and it never runs on deploy.

    uv run python -m ops.rebaseline --carrier "The Hartford" [--url-contains state_appetite] [--batch 6]
    uv run python -m ops.rebaseline SOURCE_ID [SOURCE_ID ...]

Runs go out in batches; each batch is waited for and its outcomes printed before the next starts, so a
lost run is seen at once, not days later. Exit 1 if any run ended other than `ok` or never finished.
Needs the queue's Redis: run it where the worker runs.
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
from core.db.repositories.runs import fetch_run_outcomes
from core.db.repositories.sources import fetch_carrier_source_ids
from core.ingest_trigger import start_rebaseline
from core.models.context import GLOBAL
from core.models.runs import Queue, TriggerError

POLL_SECONDS = 10


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("sources", nargs="*", type=UUID)
    p.add_argument("--carrier", help="a GLOBAL carrier's name, as in `carriers`")
    p.add_argument("--url-contains", default="")
    p.add_argument("--batch", type=int, default=6)
    p.add_argument("--wait", type=int, default=900, help="seconds to wait for one batch")
    args = p.parse_args(argv)
    if bool(args.sources) == bool(args.carrier):
        p.error("name the sources: either source ids or --carrier, not both, never neither")
    return args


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
    engine = create_engine(settings, DbRole.SERVICE)
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_queue_url))

    async def enqueue(run_id: UUID, queue: Queue) -> None:
        if not await pool.enqueue_job("ingest_job", str(run_id), _queue_name=queue.value):
            raise RuntimeError("not queued")

    ok = True
    try:
        sources = list(args.sources)
        if args.carrier:
            async with plain_session(engine) as s:
                sources = await fetch_carrier_source_ids(s, GLOBAL, args.carrier, args.url_contains)
        print(f"{len(sources)} sources")
        for i in range(0, len(sources), args.batch):
            started: list[UUID] = []
            for sid in sources[i : i + args.batch]:
                try:
                    started.append((await start_rebaseline(engine, enqueue, sid)).run_id)
                except TriggerError as refused:
                    print(f"  {sid} refused: {refused.code}")
                    ok = False
            outcomes = await _wait(engine, started, args.wait)
            print(f"== batch {i // args.batch + 1}")
            for rid, (outcome, reason) in outcomes.items():
                print(f"  {rid} {outcome} {reason or ''}")
                ok = ok and outcome == "ok"
            if any(o == "pending" for o, _ in outcomes.values()):
                print("STOPPING: a run did not finish in time")
                return False
    finally:
        await pool.aclose()
        await engine.dispose()
    return ok


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
