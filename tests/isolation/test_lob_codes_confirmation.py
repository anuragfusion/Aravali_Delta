"""Several codes for one printed line (migration 0043) are written only through confirm_lob_entry_codes,
which only the service role may run. No ingest, agency or API role can set them. NEVER DELETED."""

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
LOB = LegendCandidate(1, "lob", None, False, "printed-line-1", "Section: printed-line-1")


@pytest_asyncio.fixture
async def entry(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        doc = await make_document(s, GLOBAL, await make_source(s, GLOBAL))
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await legend.insert_legend_entries(s, doc, [LOB])
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return (await legend.fetch_legend_entries(s, doc))[0].entry_id


async def test_no_ingest_or_agency_role_can_set_lob_codes(engines: Any, entry: UUID) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        code = await s.scalar(text("SELECT lob_code FROM lines_of_business ORDER BY 1 LIMIT 1"))
    for role in (DbRole.GLOBAL, DbRole.TENANT, DbRole.API):
        with pytest.raises(DBAPIError):
            async with tenant_session(engines[role], TenantContext(tenant)) as s:
                await s.execute(text("INSERT INTO legend_entry_codes VALUES (:e, :c)"),
                                {"e": entry, "c": code})  # fmt: skip
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(engines[role], TenantContext(tenant)) as s:
                await s.execute(
                    text("SELECT confirm_lob_entry_codes(:e, ARRAY[:c], 'anurag')"),
                    {"e": entry, "c": code},
                )
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = await s.scalar(text("SELECT count(*) FROM legend_entry_codes WHERE entry_id = :e"),
                           {"e": entry})  # fmt: skip
        parent = await s.scalar(text("SELECT code FROM document_legend_entries WHERE entry_id = :e"),
                                {"e": entry})  # fmt: skip
    assert (n, parent) == (0, None)
