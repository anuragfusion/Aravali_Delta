"""Invariant 19, option b (ADR 0012): level-2 facts need a human-confirmed chunk. NEVER DELETED."""

from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.models.context import TenantContext
from core.models.ids import uuid7
from tests.factories import make_carrier, make_chunk, make_document, make_source, make_tenant

pytestmark = pytest.mark.isolation


@pytest_asyncio.fixture
async def w(engines: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        source = await make_source(s, tenant)
        doc = await make_document(s, tenant, source)
        carrier = await make_carrier(s)
        lob = f"test-lob-{uuid4().hex[:10]}"
        await s.execute(
            text("INSERT INTO lines_of_business (lob_code, name) VALUES (:l, 'test line')"),
            {"l": lob},
        )
        # a level-2 chunk that is quarantined and unconfirmed, and one that is confirmed
        raw = await make_chunk(
            s,
            tenant,
            source,
            doc,
            state="quarantined",
            quarantine_reason="awaiting_human_confirmation",
        )
        ok = await make_chunk(s, tenant, source, doc)  # factory confirms live level-2 chunks
    return {
        "tenant": tenant,
        "carrier": carrier,
        "lob": lob,
        "raw": raw,
        "ok": ok,
        "engines": engines,
    }


async def fact(w: dict[str, Any], chunk: UUID, **over: Any) -> None:
    row = {
        "id": uuid7(),
        "t": w["tenant"],
        "c": w["carrier"],
        "l": w["lob"],
        "ch": chunk,
        "state": "live",
        "auth": "carrier_to_agency",
        "rank": 50,
        "conf": True,
    } | over
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO carrier_jurisdiction_status (status_id, tenant_id, carrier_id, "
                "jurisdiction_code, lob_code, status, source_chunk_id, authority_type, "
                "authority_rank, state, source_confirmed) VALUES (:id, :t, :c, 'US-TX', :l, "
                "'active', :ch, :auth, :rank, :state, :conf)"
            ),
            row,
        )


async def test_a_live_level2_fact_cannot_rest_on_an_unconfirmed_chunk(w: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await fact(w, w["raw"], conf=False)  # claims live without confirmation: CHECK
    with pytest.raises(IntegrityError):
        await fact(w, w["raw"], conf=True)  # lies about it: the foreign key catches the lie


async def test_a_quarantined_level2_fact_may_rest_on_an_unconfirmed_chunk(
    w: dict[str, Any],
) -> None:
    await fact(w, w["raw"], state="quarantined", conf=False)


async def test_a_live_level2_fact_on_a_confirmed_chunk_is_allowed(w: dict[str, Any]) -> None:
    await fact(w, w["ok"])


async def test_a_fact_cannot_claim_a_different_authority_than_its_chunk(w: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):  # tenant facts cannot be carrier_published
        await fact(w, w["ok"], auth="carrier_published", rank=10, conf=False)


async def test_a_chunk_cannot_be_unconfirmed_while_a_live_fact_relies_on_it(
    w: dict[str, Any],
) -> None:
    await fact(w, w["ok"])
    with pytest.raises(IntegrityError):
        async with plain_session(w["engines"][DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "UPDATE chunk_ledger SET confirmed_by = NULL, confirmed_at = NULL WHERE chunk_id = :c"
                ),
                {"c": w["ok"]},
            )


async def test_a_live_level2_chunk_must_be_confirmed(w: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        async with plain_session(w["engines"][DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "UPDATE chunk_ledger SET state = 'live', quarantine_reason = NULL WHERE chunk_id = :c"
                ),
                {"c": w["raw"]},
            )


@pytest.mark.parametrize("role", [DbRole.TENANT, DbRole.GLOBAL])
async def test_ingest_roles_cannot_confirm_anything(role: DbRole, w: dict[str, Any]) -> None:
    with pytest.raises(DBAPIError):
        async with tenant_session(w["engines"][role], TenantContext(w["tenant"])) as s:
            await s.execute(
                text("UPDATE chunk_ledger SET confirmed_by = 'me', confirmed_at = now()")
            )
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        for priv in ("INSERT", "UPDATE"):
            assert (
                await s.scalar(
                    text("SELECT has_column_privilege(:r, 'chunk_ledger', 'confirmed_by', :p)"),
                    {"r": f"aravali_{role.value}", "p": priv},
                )
                is False
            )
