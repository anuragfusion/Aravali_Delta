"""Legend entries: no ingest role sets a level; agencies read GLOBAL entries and never write them.

Invariant 1. NEVER DELETED.
"""

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.db.repositories import legend
from core.enrichment.legend_candidates import LegendCandidate
from core.models.context import TenantContext
from tests.factories import GLOBAL, make_document, make_source, make_tenant

pytestmark = pytest.mark.isolation
ROW = LegendCandidate(1, "legend", "*", False, "status-1", "Legend: * = status-1")


@pytest_asyncio.fixture
async def w(engines: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        doc = await make_document(s, GLOBAL, await make_source(s, GLOBAL))
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await legend.insert_legend_entries(s, doc, [ROW])
    return {"e": engines, "tenant": tenant, "doc": doc}


@pytest.mark.parametrize("role", [DbRole.GLOBAL, DbRole.TENANT, DbRole.API])
async def test_no_ingest_role_can_set_a_legend_level(role: DbRole, w: dict[str, Any]) -> None:
    sql = "UPDATE document_legend_entries SET level = 'target', confirmed_by = 'anurag'"
    with pytest.raises(DBAPIError):
        async with tenant_session(w["e"][role], TenantContext(w["tenant"])) as s:
            await s.execute(text(sql))
    async with plain_session(w["e"][DbRole.SERVICE]) as s:
        sql = "SELECT count(*) FROM document_legend_entries WHERE level IS NOT NULL AND document_id = :d"
        assert await s.scalar(text(sql), {"d": w["doc"]}) == 0


async def test_an_agency_cannot_write_a_legend_entry(w: dict[str, Any]) -> None:
    for role in (DbRole.API, DbRole.TENANT):
        with pytest.raises(DBAPIError, match="permission denied|row-level security"):
            async with tenant_session(w["e"][role], TenantContext(w["tenant"])) as s:
                await legend.insert_legend_entries(s, UUID(str(w["doc"])), [replace(ROW, page=2)])


async def test_an_agency_can_read_a_global_legend_entry(w: dict[str, Any]) -> None:
    async with tenant_session(w["e"][DbRole.API], TenantContext(w["tenant"])) as s:
        (e,) = await legend.fetch_legend_entries(s, w["doc"])
    assert (e.wording, e.level) == ("status-1", None)


@pytest.mark.parametrize(
    "sql",
    ["UPDATE document_legend_entries SET level = 'target'", "DELETE FROM document_legend_entries"],
)
async def test_not_even_the_service_role_can_update_or_delete_an_entry(
    sql: str, w: dict[str, Any]
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with plain_session(w["e"][DbRole.SERVICE]) as s:
            await s.execute(text(sql))


@pytest.mark.parametrize("role", [DbRole.API, DbRole.TENANT, DbRole.GLOBAL])
async def test_only_the_service_role_can_call_the_confirm_function(
    role: DbRole, w: dict[str, Any]
) -> None:
    (e,) = await _entries(w)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(w["e"][role], TenantContext(w["tenant"])) as s:
            await s.execute(
                text("SELECT confirm_legend_entry(:e, 'target', 'anurag')"), {"e": e.entry_id}
            )


async def _entries(w: dict[str, Any]) -> list[Any]:
    async with plain_session(w["e"][DbRole.SERVICE]) as s:
        return await legend.fetch_legend_entries(s, w["doc"])
