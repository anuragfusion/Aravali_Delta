"""Sessions. The ONLY place tenant context reaches Postgres.

`app.tenant_id` is set with set_config(..., is_local => true), the parameterisable form of
SET LOCAL. It cannot outlive the transaction, so a pooled connection never carries the previous
request's tenant (docs/13, "the connection-pool case"). A session-level SET is a bug.
"""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from core.config.settings import DbRole, Settings
from core.models.context import TenantContext
from core.models.runs import Queue

TENANT_GUC = "app.tenant_id"
GROUPS_GUC = "app.group_scopes"

_SET_CONTEXT = text(
    "SELECT set_config(:tenant_guc, :tenant, true), set_config(:groups_guc, :groups, true)"
)


def create_engine(settings: Settings, role: DbRole, *, pool_size: int = 5) -> AsyncEngine:
    return create_async_engine(settings.dsn(role), pool_size=pool_size, pool_pre_ping=True)


@asynccontextmanager
async def tenant_session(engine: AsyncEngine, ctx: TenantContext) -> AsyncIterator[AsyncSession]:
    """One transaction with the tenant context set LOCAL. Commits on success, rolls back on error.

    Parallel scope queries must each call this for themselves (own transaction, own context).
    """
    async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
        await session.execute(
            _SET_CONTEXT,
            {
                "tenant_guc": TENANT_GUC,
                "tenant": ctx.tenant_id,
                "groups_guc": GROUPS_GUC,
                "groups": ",".join(ctx.group_scopes),
            },
        )
        yield session


@asynccontextmanager
async def plain_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A transaction with NO tenant context: global-ingest, service and migration-adjacent work."""
    async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
        yield session


def queue_session(
    engine: AsyncEngine, queue: Queue, tenant_id: str
) -> AbstractAsyncContextManager[AsyncSession]:
    """tenant-ingest always runs under a tenant context; global-ingest under none."""
    if queue is Queue.TENANT:
        return tenant_session(engine, TenantContext(tenant_id))
    return plain_session(engine)
