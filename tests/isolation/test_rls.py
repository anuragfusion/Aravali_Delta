"""Tenant isolation at the database (docs/13-isolation.md). NEVER DELETED.

Everything here runs through the least-privileged app roles; a suite run as owner or superuser
would prove nothing. Setup rows are written by the service role.
"""

from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from core.config.settings import DbRole, Settings
from core.db import create_engine, plain_session, tenant_session
from core.models.context import TenantContext
from tests.factories import (
    GLOBAL,
    make_chain,
    make_document,
    make_source,
    make_tenant,
    new_tenant_id,
)

pytestmark = pytest.mark.isolation

Engines = dict[DbRole, AsyncEngine]


@pytest_asyncio.fixture(scope="module")
async def world(engines: Engines) -> dict[str, tuple[UUID, UUID, UUID]]:
    """Two agencies and the GLOBAL tier, each with one live chunk."""
    out: dict[str, tuple[UUID, UUID, UUID]] = {}
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for name in ("A", "B"):
            tid = await make_tenant(s, new_tenant_id())
            out[name] = (*await make_chain(s, tid),)  # type: ignore[assignment]
            out[f"tid_{name}"] = tid  # type: ignore[assignment]
        out["G"] = (*await make_chain(s, GLOBAL),)  # type: ignore[assignment]
    return out


async def visible_chunks(engine: AsyncEngine, tenant_id: str) -> set[UUID]:
    async with tenant_session(engine, TenantContext(tenant_id)) as s:
        rows = await s.execute(text("SELECT chunk_id FROM chunk_ledger"))
        return {r[0] for r in rows}


@pytest.mark.parametrize("role", [DbRole.API, DbRole.TENANT])
async def test_tenant_sees_own_and_global_but_never_another_tenant(
    role: DbRole, engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    seen = await visible_chunks(engines[role], world["tid_A"])  # type: ignore[arg-type]
    assert world["A"][2] in seen
    assert world["G"][2] in seen
    assert world["B"][2] not in seen


async def test_each_tenant_is_blind_to_the_other(
    engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    assert world["A"][2] not in await visible_chunks(engines[DbRole.API], world["tid_B"])  # type: ignore[arg-type]


@pytest.mark.parametrize("role", [DbRole.API, DbRole.TENANT])
async def test_agency_roles_cannot_insert_into_global(role: DbRole, engines: Engines) -> None:
    with pytest.raises(DBAPIError):
        async with tenant_session(engines[role], TenantContext(new_tenant_id())) as s:
            await make_source(s, GLOBAL)


async def test_agency_role_cannot_insert_for_another_tenant(
    engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    with pytest.raises(DBAPIError):
        async with tenant_session(engines[DbRole.TENANT], TenantContext(world["tid_A"])) as s:  # type: ignore[arg-type]
            await make_source(s, world["tid_B"])  # type: ignore[arg-type]


@pytest.mark.parametrize("role", [DbRole.API, DbRole.TENANT])
async def test_updating_global_rows_affects_nothing(
    role: DbRole, engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    try:
        async with tenant_session(engines[role], TenantContext(world["tid_A"])) as s:  # type: ignore[arg-type]
            result = await s.execute(
                text("UPDATE chunk_ledger SET text='tampered' WHERE tenant_id='GLOBAL'")
            )
            assert result.rowcount == 0
    except DBAPIError:
        pass  # refusing outright is equally acceptable
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = await s.scalar(text("SELECT count(*) FROM chunk_ledger WHERE text='tampered'"))
    assert n == 0


async def test_global_role_never_sees_tenant_rows(
    engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        tenants = {
            r[0] for r in await s.execute(text("SELECT DISTINCT tenant_id FROM chunk_ledger"))
        }
    assert tenants == {GLOBAL}


async def test_global_role_cannot_write_a_tenant_row(
    engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    with pytest.raises(DBAPIError):
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            await make_source(s, world["tid_A"])  # type: ignore[arg-type]


async def test_missing_context_never_returns_tenant_rows(
    engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    """GLOBAL rows may be readable without context (policy OR); a tenant's rows must never be."""
    for role in (DbRole.API, DbRole.TENANT):
        try:
            async with plain_session(engines[role]) as s:
                seen = {r[0] for r in await s.execute(text("SELECT chunk_id FROM chunk_ledger"))}
        except DBAPIError:
            continue  # failing closed is fine
        assert world["A"][2] not in seen and world["B"][2] not in seen


async def test_pooled_connection_does_not_inherit_the_previous_tenant(
    settings: Settings, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    engine = create_engine(settings, DbRole.API, pool_size=1)
    try:
        async with tenant_session(engine, TenantContext(world["tid_A"])) as s:  # type: ignore[arg-type]
            pid_a = await s.scalar(text("SELECT pg_backend_pid()"))
        async with plain_session(engine) as s:
            pid_b = await s.scalar(text("SELECT pg_backend_pid()"))
            leaked = await s.scalar(text("SELECT current_setting('app.tenant_id', true)"))
        assert pid_a == pid_b, "test is vacuous unless the same connection was reused"
        assert not leaked
        try:  # failing closed (no context) is the expected outcome; returning A's rows is the bug
            async with plain_session(engine) as s:
                seen = {r[0] for r in await s.execute(text("SELECT chunk_id FROM chunk_ledger"))}
            assert world["A"][2] not in seen
        except DBAPIError:
            pass
    finally:
        await engine.dispose()


@pytest.mark.parametrize("bad", ["", "GLOBAL", "agy_", "AGY_x", "agy_a;b", "tenant"])
async def test_app_tenant_rejects_unusable_values(bad: str, engines: Engines) -> None:
    with pytest.raises(DBAPIError):
        async with plain_session(engines[DbRole.API]) as s:
            await s.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": bad})
            await s.execute(text("SELECT app_tenant()"))


async def test_a_row_cannot_reference_another_tenants_row(
    engines: Engines, world: dict[str, tuple[UUID, UUID, UUID]]
) -> None:
    """Composite FKs: a document of tenant B cannot hang off tenant A's source."""
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await make_document(s, world["tid_B"], world["A"][0])  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["agy_a:b", "agy_a*", "agy_a b", "agy_", "AGY_x", ""])
async def test_tenant_id_shape_is_enforced_in_the_database(bad: str, engines: Engines) -> None:
    with pytest.raises(DBAPIError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await make_tenant(s, bad)


async def test_null_tenant_id_is_rejected_not_defaulted(engines: Engines) -> None:
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "INSERT INTO sources_registry (source_id, tenant_id, source_type, status) "
                    "VALUES (gen_random_uuid(), NULL, 'upload', 'active')"
                )
            )


async def test_app_roles_are_not_privileged(engines: Engines) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        rows = await s.execute(
            text(
                "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname LIKE 'aravali\\_%'"
            )
        )
        roles = {r[0]: (r[1], r[2]) for r in rows}
    assert set(roles) >= {f"aravali_{r.value}" for r in DbRole}
    assert all(flags == (False, False) for flags in roles.values()), roles
