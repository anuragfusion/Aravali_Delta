"""The API's way onto the ingest queues (arq). A job is a run id and nothing else (docs/13): the run
row is committed first, then its id is queued. `core/` takes this as a plain callable because it
may not import arq (import-linter)."""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from core.config.settings import Settings
from core.models.runs import Queue

Enqueue = Callable[[UUID, Queue], Awaitable[None]]


def build_enqueuer(settings: Settings) -> Enqueue:
    """Lazy: the pool is opened on first use, so building the app never needs Redis."""
    pool: dict[str, Any] = {}

    async def enqueue(run_id: UUID, queue: Queue) -> None:
        if "p" not in pool:
            pool["p"] = await create_pool(RedisSettings.from_dsn(settings.redis_queue_url))
        arq: ArqRedis = pool["p"]
        await arq.enqueue_job("ingest_job", str(run_id), _queue_name=queue.value)

    return enqueue
