"""Migration 0028: what an INSERT into ingestion_runs may never carry, for every role that can insert.

A row CHECK cannot tell an insert from an update and cannot look at another row, so these two rules
live in a BEFORE INSERT trigger. The trigger is not SECURITY DEFINER: its lookup runs under the
inserting role's row security, so the third test proves each role can see the run it releases.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import DbRole
from core.db import plain_session
from core.db.session import tenant_session
from core.models.context import TenantContext
from tests.factories import make_tenant
from tests.g2c_release_helpers import GLOBAL, seed_run

pytestmark = pytest.mark.integration
ROLES = [DbRole.SERVICE, DbRole.TENANT, DbRole.GLOBAL, DbRole.API]
AT = datetime(2026, 1, 1, tzinfo=UTC)
BORN_REVIEWED = "a run is never inserted already reviewed"
NOT_APPROVED = "a release run must point at an approved halted run"
INSERT = (
    "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_object_key, outcome,"
    " mode, release_of, created_at, reviewed_by, reviewed_at, review_decision)"
    " VALUES (:r, :t, :q, :tr, 'k', :o, :m, :ro, now(), :by, :at, :d)"
)


async def scope_for(engines: Any, role: DbRole) -> str:
    if role is DbRole.GLOBAL:
        return GLOBAL
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_tenant(s)


@asynccontextmanager
async def as_role(engines: Any, role: DbRole, tenant: str) -> AsyncIterator[AsyncSession]:
    if tenant == GLOBAL or role is DbRole.SERVICE:
        async with plain_session(engines[role]) as s:
            yield s
    else:
        async with tenant_session(engines[role], TenantContext(tenant)) as s:
            yield s


async def insert(engines: Any, role: DbRole, tenant: str, **row: Any) -> None:
    queue = "global-ingest" if tenant == GLOBAL else "tenant-ingest"
    p = {"r": uuid4(), "t": tenant, "q": queue, "tr": uuid4(), "o": "pending", "m": "normal",
         "ro": None, "by": None, "at": None, "d": None, **row}  # fmt: skip
    async with as_role(engines, role, tenant) as s:
        await s.execute(text(INSERT), p)


async def refused(engines: Any, role: DbRole, tenant: str, **row: Any) -> str:
    with pytest.raises(DBAPIError) as err:
        await insert(engines, role, tenant, **row)
    return str(err.value)


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    "review",
    [{"d": "approved"}, {"by": "x"}, {"at": AT}],
    ids=["decision", "reviewer", "time"],
)
async def test_a_run_is_never_inserted_already_reviewed(
    engines: Any, role: DbRole, review: dict[str, Any]
) -> None:
    tenant = await scope_for(engines, role)
    full = {"o": "halted", "by": "x", "d": "approved", **review}
    full["at"] = AT
    assert BORN_REVIEWED in await refused(engines, role, tenant, **full)
    assert BORN_REVIEWED in await refused(engines, role, tenant, o="halted", **review)


async def _target(engines: Any, tenant: str, kind: str) -> UUID:
    if kind == "undecided":
        return await seed_run(engines, tenant)
    if kind == "rejected":
        run = await seed_run(engines, tenant)
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text("UPDATE ingestion_runs SET reviewed_by = 'x', reviewed_at = now(),"
                     " review_decision = 'rejected' WHERE run_id = :r"), {"r": run},
            )  # fmt: skip
        return run
    if kind == "a_release_run":
        halted = await seed_run(engines, tenant, reviewed=True)
        return await seed_run(engines, tenant, outcome="halted", mode="release", release_of=halted)
    return await seed_run(engines, tenant, outcome=kind)  # a run that never halted


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("kind", ["undecided", "rejected", "a_release_run", "ok", "error"])
async def test_a_release_run_can_only_point_at_an_approved_halted_run(
    engines: Any, role: DbRole, kind: str
) -> None:
    tenant = await scope_for(engines, role)
    target = await _target(engines, tenant, kind)
    msg = await refused(engines, role, tenant, m="release", ro=target)
    assert NOT_APPROVED in msg, msg


@pytest.mark.parametrize("role", ROLES)
async def test_the_inserting_role_can_see_the_target_run(engines: Any, role: DbRole) -> None:
    """The legitimate insert, per role: an approved halted run in the role's own scope. If row
    security hid the target, the trigger would refuse it as 'not approved' while the run exists."""
    tenant = await scope_for(engines, role)
    halted = await seed_run(engines, tenant, reviewed=True)
    await insert(engines, role, tenant, m="release", ro=halted)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = (
            await s.execute(
                text("SELECT count(*) FROM ingestion_runs WHERE release_of = :h"), {"h": halted}
            )
        ).scalar_one()
    assert n == 1
