"""The ingestion job. Thin: everything it does is in core/ingest.py."""

from typing import Any
from uuid import UUID

from arq import Retry

from core.hashing.apply import SourceBusyError
from core.ingest import IngestDeps, run_ingest_bounded
from core.llm.errors import GatewayError
from worker.resources import WorkerResources

BUSY_RETRY_SECONDS = 60
GATEWAY_RETRY_SECONDS = (
    120  # arq stops after its max_tries; the run is already recorded as an error
)


async def ingest_job(ctx: dict[str, Any], run_id: str) -> str:
    """The payload is the run id and nothing else. A refusal returns "error" (retrying cannot
    help); a busy source is retried later; anything unexpected is raised after it is recorded."""
    res: WorkerResources = ctx["res"]
    deps = IngestDeps(res.queue, res.engine, res.gateway, res.store, res.settings)
    try:
        budget = (
            res.settings.ingest_job_timeout_seconds - res.settings.ingest_timeout_margin_seconds
        )
        result = await run_ingest_bounded(deps, UUID(run_id), budget)
    except SourceBusyError as busy:
        raise Retry(defer=BUSY_RETRY_SECONDS) from busy
    except GatewayError as down:  # the provider dropped a call even after the gateway's retries
        raise Retry(defer=GATEWAY_RETRY_SECONDS) from down
    return result.outcome
