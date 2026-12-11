"""A lob entry's code is written only through confirm_lob_entry, which only the service role may run.

Invariant 1 / 18 (no agency or ingest path writes a code). NEVER DELETED. ADR 0050 addendum.
"""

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
RAW = (
    "INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, kind, mark, "
    "wording, evidence{cols}) VALUES (gen_random_uuid(), :d, 'GLOBAL', 1, :k, :m, 'w', 'e'{vals})"
)


def raw(cols: str = "", vals: str = "") -> Any:
    return text(RAW.format(cols=cols, vals=vals))


@pytest_asyncio.fixture
async def doc(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_document(s, GLOBAL, await make_source(s, GLOBAL))


@pytest_asyncio.fixture
async def real_code(engines: Any) -> str:
    """A code that exists in the reference table (the seeds load it); read, never inserted here."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        code = await s.scalar(
            text("SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 1")
        )
    assert code, "the test database has no lines_of_business rows (run the seeds)"
    return str(code)


async def stored(engines: Any, doc: UUID) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.fetch_legend_entries(s, doc)


async def add(engines: Any, doc: UUID, cand: LegendCandidate = LOB) -> UUID:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [cand]) == 1
    return (await stored(engines, doc))[0].entry_id


async def test_an_agency_role_cannot_write_a_code(engines: Any, doc: UUID, real_code: str) -> None:
    entry = await add(engines, doc)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    sets = "SET code = :c, confirmed_by = 'anurag'"
    for role in (DbRole.GLOBAL, DbRole.TENANT, DbRole.API):
        with pytest.raises(DBAPIError):
            async with tenant_session(engines[role], TenantContext(tenant)) as s:
                await s.execute(text(f"UPDATE document_legend_entries {sets}"), {"c": real_code})
        with pytest.raises(DBAPIError):  # nor insert one
            async with tenant_session(engines[role], TenantContext(tenant)) as s:
                await s.execute(
                    raw(", code", ", :c"), {"d": doc, "k": "lob", "m": None, "c": real_code}
                )
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(engines[role], TenantContext(tenant)) as s:
                await s.execute(
                    text("SELECT confirm_lob_entry(:e, :c, 'anurag')"), {"e": entry, "c": real_code}
                )
    assert (await stored(engines, doc))[0].code is None
