"""Re-baseline or re-enrich named sources: re-derive from the bytes already stored for each (ADR 0040,
ADR 0044). `--mode re_enrich` keeps the parser and redoes the enrichment; it halts like a crawl when
the enrichment changes more than 30% of a source, and a person releases it. An operator's explicit
action: there is no "all sources" default and it never runs on deploy.

    uv run python -m ops.rebaseline --carrier "The Hartford" [--url-contains state_appetite] [--batch 6]
    uv run python -m ops.rebaseline SOURCE_ID [SOURCE_ID ...]
    uv run python -m ops.rebaseline --mode re_enrich --carrier "The Hartford" --url-contains _ny

Runs go out in batches; each batch is waited for and its outcomes printed before the next starts, so a
lost run is seen at once, not days later. Exit 1 if any run ended other than `ok` or never finished.
Needs the queue's Redis: run it where the worker runs.
"""

import argparse
import asyncio
import sys
import time
from typing import Any
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings

from core.config.settings import DbRole, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.runs import fetch_run_changes, fetch_run_outcomes
from core.db.repositories.sources import fetch_carrier_source_ids
from core.ingest_trigger import start_re_enrich, start_rebaseline
from core.models.context import GLOBAL
from core.models.runs import Queue, TriggerError
from ops.batch_signals import print_signals

POLL_SECONDS = 10


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("sources", nargs="*", type=UUID)
    p.add_argument("--carrier", help="a GLOBAL carrier's name, as in `carriers`")
    p.add_argument("--url-contains", default="")
    p.add_argument("--batch", type=int, default=6)
    p.add_argument("--wait", type=int, default=900, help="seconds to wait for one batch")
    p.add_argument(
        "--mode",
        choices=("rebaseline", "re_enrich", "enrich_retry"),
        default="rebaseline",
        help="rebaseline: a new parser on the stored bytes (ADR 0040); re_enrich: the same parser, "
        "the enrichment deployed now, on live chunks (ADR 0044); enrich_retry: failed chunks now",
    )
    p.add_argument(
        "--allow-changes",
        action="store_true",
        help="run in batches and do not stop when a run inserts or retires; by default one source "
        "at a time, stopping at the first run that is not ok or changes anything",
    )
    args = p.parse_args(argv)
    if bool(args.sources) == bool(args.carrier):
        p.error("name the sources: either source ids or --carrier, not both, never neither")
    args.stop_on_change = not args.allow_changes and args.mode != "enrich_retry"  # a retry's job
    if args.stop_on_change:
        args.batch = 1  # stop BEFORE the next source, not after a batch (2026-12-08, Chubb retry1)
    return args


def stop_reason(
    outcomes: dict[UUID, tuple[str, str | None]], changes: dict[UUID, tuple[int, int, int] | None]
) -> str | None:
    """Why the runner stops after these runs, or None: a run not ok, or one that changed anything."""
    for rid, (outcome, reason) in outcomes.items():
        if outcome != "ok":
            return f"{rid} {outcome} {reason or ''}".rstrip()
        counts = changes.get(rid)
        if counts is None:  # not recorded is unknown, never zero
            return f"{rid} counts not recorded"
        inserted, retired, swept = counts
        if inserted or retired or swept:
            return f"{rid} inserted {inserted}, retired {retired}, leftovers {swept}"
    return None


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


async def _start(engine: AsyncEngine, enqueue: Any, sid: UUID, mode: str) -> Any:
    if mode == "rebaseline":
        return await start_rebaseline(engine, enqueue, sid)
    return await start_re_enrich(engine, enqueue, sid, mode)


async def _go_on(
    engine: AsyncEngine,
    args: argparse.Namespace,
    started: list[UUID],
    outcomes: dict[UUID, tuple[str, str | None]],
) -> bool:
    """False, saying why, when the runner must stop before the next batch."""
    if any(o == "pending" for o, _ in outcomes.values()):
        print("STOPPING: a run did not finish in time")
        return False
    if not args.stop_on_change:
        return True
    async with plain_session(engine) as s:
        changes = await fetch_run_changes(s, started)
    if why := stop_reason(outcomes, changes):
        print(f"STOPPING: {why}")
        return False
    return True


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
                    started.append((await _start(engine, enqueue, sid, args.mode)).run_id)
                except TriggerError as refused:
                    print(f"  {sid} refused: {refused.code}")
                    ok = False
            outcomes = await _wait(engine, started, args.wait)
            print(f"== batch {i // args.batch + 1}")
            for rid, (outcome, reason) in outcomes.items():
                print(f"  {rid} {outcome} {reason or ''}")
                ok = ok and outcome == "ok"
            if not await _go_on(engine, args, started, outcomes):
                return False
    finally:
        await pool.aclose()
        await print_signals(engine, settings.rows_fell_ratio)
        await engine.dispose()
    return ok


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
