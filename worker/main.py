"""arq worker entrypoints. Two queues, two DB roles, two processes (docs/13)."""

from typing import Any

from arq.connections import RedisSettings
from arq.cron import cron

from core.config.settings import get_settings
from core.llm.embedding_check import wait_for_embedding_model
from core.models.runs import Queue
from core.observability.logging import configure_logging
from worker.jobs.enrich_retry import enrich_retry_tick
from worker.jobs.ingest import ingest_job
from worker.jobs.noop import noop_job
from worker.resources import build_resources


async def _startup(queue: Queue, ctx: dict[str, Any]) -> None:
    configure_logging()
    settings = get_settings()
    ctx["res"] = build_resources(settings, queue)
    # Fails the worker (loudly, before any job) if the gateway runs another embedding model.
    await wait_for_embedding_model(ctx["res"].http, settings)


async def _shutdown(ctx: dict[str, Any]) -> None:
    await ctx["res"].http.aclose()
    await ctx["res"].engine.dispose()


async def _tenant_startup(ctx: dict[str, Any]) -> None:
    await _startup(Queue.TENANT, ctx)


async def _global_startup(ctx: dict[str, Any]) -> None:
    await _startup(Queue.GLOBAL, ctx)


class TenantWorkerSettings:
    functions = [noop_job, ingest_job]
    queue_name = Queue.TENANT.value
    job_timeout = get_settings().ingest_job_timeout_seconds
    max_jobs = get_settings().ingest_max_jobs
    on_startup = _tenant_startup
    on_shutdown = _shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_queue_url)


# Retry runs on the GLOBAL worker only: a tenant worker's role sees one tenant at a time, so it has no
# view to tick over. A tenant source's failed chunks are retried by an operator (ADR 0044).
_EVERY = get_settings().enrich_retry_every_minutes


class GlobalWorkerSettings:
    functions = [noop_job, ingest_job]
    cron_jobs = [cron(enrich_retry_tick, minute=set(range(0, 60, _EVERY)), unique=True)]
    queue_name = Queue.GLOBAL.value
    job_timeout = get_settings().ingest_job_timeout_seconds
    max_jobs = get_settings().ingest_max_jobs
    on_startup = _global_startup
    on_shutdown = _shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_queue_url)
