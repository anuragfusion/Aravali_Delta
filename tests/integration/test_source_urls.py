"""fetch_source_urls (core/db/repositories/sources.py): the web address of each guide a page cites, so the
test assistant can link to the cited page. Fictitious hosts. A service session reads every row, so the
function itself never hands one agency another agency's address."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.sources import fetch_source_urls
from tests.factories import make_source, make_tenant

pytestmark = pytest.mark.integration


async def _with_url(s: AsyncSession, tenant: str, url: str | None) -> UUID:
    sid = await make_source(s, tenant, "carrier_site" if tenant == "GLOBAL" else "upload")
    await s.execute(
        text("UPDATE sources_registry SET url = :u WHERE source_id = :s"), {"u": url, "s": sid}
    )
    return sid


async def test_fetch_source_urls_returns_each_guide_url(engines: Any) -> None:
    url = f"https://carrier.example/{uuid4().hex}.pdf"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        guide, none = await _with_url(s, "GLOBAL", url), await _with_url(s, "GLOBAL", None)
        got = await fetch_source_urls(s, tenant, [guide, none])
    assert got == {guide: url}  # a source with no address has no entry, never None


async def test_fetch_source_urls_never_returns_another_agencys_url(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        mine, theirs = await make_tenant(s), await make_tenant(s)
        own = await _with_url(s, mine, f"https://agency.example/{uuid4().hex}.pdf")
        other = await _with_url(s, theirs, f"https://agency.example/{uuid4().hex}.pdf")
        got = await fetch_source_urls(s, mine, [own, other])
    assert list(got) == [own]
