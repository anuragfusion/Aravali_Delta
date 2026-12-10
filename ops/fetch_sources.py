"""Fetch a carrier's registered GLOBAL sources once and start an ingest run for each PDF. One-time,
never scheduled; an operator names the carriers (there is no "all").

    uv run python -m ops.fetch_sources --carrier "The Hartford" --dry-run    # the targets, no request
    uv run python -m ops.fetch_sources --carrier Chubb --carrier AmTrust
    uv run python -m ops.fetch_sources --carrier "The Hartford" --has-document   # already ingested only

Takes active and degraded sources only. An `html` source is recorded `unsupported_format` and not
requested unless `html_enabled` is on (a format switch, never per carrier). Every request is an attempt in `crawl_attempts`; a failure moves the source by the
owner's buckets (core/sources/fetch.py) and the batch goes on. Fetched bytes go through
start_global_run: the same PDF checks, lock and run as POST /v1/ingest/global. Needs the queue's
Redis and the object store: run it where the worker runs. Check the ops view afterwards.
"""

import argparse
import asyncio
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from arq import create_pool
from arq.connections import RedisSettings

from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.crawl import (
    FetchTarget,
    fetch_fetch_targets,
    insert_crawl_attempt,
    touch_source_fetch_result,
)
from core.ingest_trigger import start_global_run, store_global_pdf
from core.models.runs import GlobalRunRequest, Queue, TriggerError
from core.sources.fetch import Bucket, Fetched, FetchLimits, Robots, after_failure, fetch_pdf
from core.storage.s3 import S3Store

STRIKES_ON = {
    "not_pdf": Bucket.NOT_PDF,
    "too_large": Bucket.TOO_LARGE,
}  # the trigger's own refusals


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--carrier", action="append", required=True)
    p.add_argument("--has-document", action="store_true",
                   help="only sources that already have a document: a re-fetch, expected to noop")  # fmt: skip
    p.add_argument("--no-ingest", action="store_true",
                   help="store the bytes and open no run: ingest later with ops.ingest_stored")  # fmt: skip
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


def chosen(targets: list[FetchTarget], has_document: bool) -> list[FetchTarget]:
    return [t for t in targets if t.has_document] if has_document else targets


class Fetcher:
    def __init__(self, settings: Settings, engine: AsyncEngine, client: httpx.AsyncClient,
                 start: Callable[[GlobalRunRequest], Awaitable[object]],
                 keep: Callable[[UUID, bytes, bool], Awaitable[str]] | None = None) -> None:  # fmt: skip
        self.settings, self.engine, self.client, self.start = settings, engine, client, start
        self.keep = keep  # bytes only: store them, open no run
        self.limits = FetchLimits(settings.max_pdf_bytes, settings.fetch_timeout_seconds,
                                  settings.fetch_user_agent)  # fmt: skip
        self.robots = Robots()
        self.last_hit: dict[str, float] = {}

    async def _polite(self, url: str) -> None:
        host = urlsplit(url).netloc
        wait = (
            self.last_hit.get(host, 0.0) + self.settings.fetch_host_delay_seconds - time.monotonic()
        )
        if wait > 0:
            await asyncio.sleep(wait)
        self.last_hit[host] = time.monotonic()

    async def one(self, t: FetchTarget) -> str:
        """The outcome's name. Never raises for one source: the batch goes on."""
        now = datetime.now(UTC)
        is_html = t.expected_format == "html"
        if is_html and not self.settings.html_enabled:
            await self._record(t, "unsupported_format", now, None, None)
            return "unsupported_format"
        await self._polite(t.url)
        got = await fetch_pdf(self.client, t.url, self.limits, self.robots, html=is_html)
        if got.bucket is Bucket.FETCHED:
            return await self._ingest(t, got, now)
        await self._record(t, got.bucket.value, now, got, self._after(t, got.bucket))
        return got.bucket.value

    def _after(self, t: FetchTarget, bucket: Bucket) -> tuple[str | None, int]:
        if bucket is Bucket.ROBOTS_DISALLOWED:  # our choice not to ask, not the source failing
            return None, t.consecutive_failures
        return after_failure(bucket, t.consecutive_failures, t.has_document,
                             self.settings.fetch_failure_strikes)  # fmt: skip

    async def _ingest(self, t: FetchTarget, got: Fetched, now: datetime) -> str:
        assert got.body is not None
        key: str | None = None
        try:
            if self.keep:
                key = await self.keep(t.source_id, got.body, t.expected_format == "html")
            else:
                await self.start(
                    GlobalRunRequest(got.body, t.source_id, html=t.expected_format == "html")
                )
        except TriggerError as refused:
            bucket = STRIKES_ON.get(refused.code)
            state = self._after(t, bucket) if bucket else (None, t.consecutive_failures)
            await self._record(t, f"refused_{refused.code}", now, got, state)
            return f"refused_{refused.code}"
        except Exception as exc:  # noqa: BLE001 - our side failed (store, queue): an attempt, no strike
            await self._record(t, f"error_{type(exc).__name__}", now, got, None)
            return f"error_{type(exc).__name__}"
        done = "fetched_stored" if key else "fetched"
        await self._record(t, done, now, got, (None, t.consecutive_failures), key)
        return done

    async def _record(self, t: FetchTarget, status: str, now: datetime, got: Fetched | None,  # noqa: PLR0913
                      state: tuple[str | None, int] | None, key: str | None = None) -> None:  # fmt: skip
        size = len(got.body) if got and got.body else None
        async with plain_session(self.engine) as s:
            await insert_crawl_attempt(s, t.source_id, status, now, size, key)
            if state is not None and got is not None:
                await touch_source_fetch_result(s, t.source_id, state[0], state[1],
                                                robots_allowed=got.robots_allowed)  # fmt: skip


async def run(args: argparse.Namespace) -> bool:
    settings = get_settings()
    engine = create_engine(settings, DbRole.GLOBAL)
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_queue_url))
    store = S3Store(settings)

    async def enqueue(run_id: UUID, queue: Queue) -> None:
        if not await pool.enqueue_job("ingest_job", str(run_id), _queue_name=queue.value):
            raise RuntimeError("not queued")

    async def start(req: GlobalRunRequest) -> object:
        return await start_global_run(engine, store, enqueue, settings, req)

    async def keep(source_id: UUID, pdf: bytes, html: bool) -> str:
        return await store_global_pdf(store, settings, source_id, pdf, html)

    tally: Counter[str] = Counter()
    try:
        async with httpx.AsyncClient() as client:
            f = Fetcher(settings, engine, client, start, keep if args.no_ingest else None)
            for carrier in args.carrier:
                async with plain_session(engine) as s:
                    targets = chosen(await fetch_fetch_targets(s, carrier), args.has_document)
                print(f"== {carrier}: {len(targets)} sources")
                for t in targets:
                    outcome = await _each(f, t, args.dry_run)
                    tally[outcome] += 1
                    print(f"  {outcome:<22} {t.source_id} {t.url}")
    finally:
        await pool.aclose()
        await engine.dispose()
    print(dict(tally))
    return bool(tally) and set(tally) <= {
        "fetched",
        "fetched_stored",
        "unsupported_format",
        "dry_run",
    }


async def _each(f: Fetcher, t: FetchTarget, dry: bool) -> str:
    if t.expected_format is None:
        return "not_in_source_list"  # registered before ops/global_sources_v2.csv: load it first
    if dry:
        return "dry_run"
    try:
        return await f.one(t)
    except Exception as exc:  # noqa: BLE001 - one source's surprise never stops the batch
        return f"error_{type(exc).__name__}"


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
