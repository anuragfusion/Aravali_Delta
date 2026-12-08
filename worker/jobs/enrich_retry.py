"""The enrich-retry tick (ADR 0044). Thin: everything it does is in core/ingest_trigger.py.

Retry only ever touches chunks already quarantined because enrichment failed, so it runs on a schedule:
an operator having to notice a provider outage is how a transient failure becomes a permanent gap. A
re-enrich of LIVE chunks is never scheduled: it is an operator's act (ops/rebaseline.py --mode)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from core.ingest_trigger import start_due_retries
from core.models.runs import Queue
from worker.resources import WorkerResources


async def enrich_retry_tick(ctx: dict[str, Any]) -> int:
    res: WorkerResources = ctx["res"]

    async def enqueue(run_id: UUID, queue: Queue) -> None:
        if not await ctx["redis"].enqueue_job("ingest_job", str(run_id), _queue_name=queue.value):
            raise RuntimeError("not queued")

    started = await start_due_retries(res.engine, enqueue, res.settings, datetime.now(UTC))
    return len(started)
