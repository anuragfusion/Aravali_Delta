"""A tenant that is being offboarded is refused, not served partial data (ADR 0034). The status rides in
the statement that already sets the tenant context: no extra round trip on the hot path."""

from typing import Any

import pytest
from sqlalchemy import event, text

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.models.context import TenantContext, TenantNotActiveError
from tests.factories import make_tenant

pytestmark = pytest.mark.integration


async def set_status(engines: Any, tenant: str, status: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE tenants SET status = :s WHERE tenant_id = :t"), {"s": status, "t": tenant}
        )


async def test_an_active_tenant_is_served(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    async with tenant_session(engines[DbRole.API], TenantContext(t)) as s:
        assert (await s.execute(text("SELECT 1"))).scalar_one() == 1


@pytest.mark.parametrize("status", ["offboarding", "offboarded"])
async def test_a_tenant_being_offboarded_is_refused(engines: Any, status: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    await set_status(engines, t, status)
    with pytest.raises(TenantNotActiveError):
        async with tenant_session(engines[DbRole.API], TenantContext(t)):
            pass


async def test_a_tenant_with_no_row_is_not_refused_it_just_sees_global(engines: Any) -> None:
    # the standing behaviour (tests/isolation/test_retrieve_endpoints.py): no row, only GLOBAL content
    async with tenant_session(engines[DbRole.API], TenantContext("agy_nobodyatall")) as s:
        assert (await s.execute(text("SELECT 1"))).scalar_one() == 1


async def test_the_status_check_costs_no_extra_statement(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    seen: list[str] = []
    eng = engines[DbRole.API].sync_engine

    def record(*args: Any) -> None:
        seen.append(args[2])

    event.listen(eng, "before_cursor_execute", record)
    try:
        async with tenant_session(engines[DbRole.API], TenantContext(t)):
            n_in_setup = len(seen)
    finally:
        event.remove(eng, "before_cursor_execute", record)
    assert n_in_setup == 1  # one statement sets the context AND reads the status
