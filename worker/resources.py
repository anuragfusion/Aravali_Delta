"""What a worker process holds: its queue, its DB engine (one role per queue) and the gateway."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

import httpx

from core.config.settings import DbRole, Settings
from core.config.tasks import Task
from core.db import AsyncEngine, AsyncSession, create_engine, plain_session, tenant_session
from core.db.repositories.spend import insert_spend
from core.db.repositories.tenant_models import fetch_active_alias
from core.llm.client import LlmGateway
from core.models.context import TenantContext
from core.models.runs import Queue
from core.models.spend import SpendRecord


@dataclass
class WorkerResources:
    queue: Queue
    engine: AsyncEngine
    http: httpx.AsyncClient
    gateway: LlmGateway


def session_for(
    engine: AsyncEngine, queue: Queue, tenant_id: str
) -> AbstractAsyncContextManager[AsyncSession]:
    """tenant-ingest always runs under a tenant context; global-ingest under none."""
    if queue is Queue.TENANT:
        return tenant_session(engine, TenantContext(tenant_id))
    return plain_session(engine)


def build_resources(
    settings: Settings, queue: Queue, http: httpx.AsyncClient | None = None
) -> WorkerResources:
    role = DbRole.TENANT if queue is Queue.TENANT else DbRole.GLOBAL
    engine = create_engine(settings, role)

    async def sink(rec: SpendRecord) -> None:
        async with _spend_session(engine, queue, rec.tenant_id) as session:
            await insert_spend(session, rec)

    async def resolve(tenant_id: str, task: Task) -> str | None:
        async with session_for(engine, queue, tenant_id) as session:
            return await fetch_active_alias(session, tenant_id, task.value)

    client = http or httpx.AsyncClient()
    return WorkerResources(queue, engine, client, LlmGateway(settings, client, sink, resolve))


@asynccontextmanager
async def _spend_session(
    engine: AsyncEngine, queue: Queue, tenant_id: str
) -> AsyncIterator[AsyncSession]:
    async with session_for(engine, queue, tenant_id) as session:
        yield session
