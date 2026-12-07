"""Invariants 5 and 19 in the database, not in a convention: no ingest or request role can UPDATE an
appetite row, a status row, a predicate or an SOP rule (one concern: no app role edits an
authority-bearing table). A fact is superseded by a new row (insert), never edited; the only writer of `state`
and `source_confirmed` is the owner-run review function (0024). NEVER DELETED."""

from typing import Any
from uuid import uuid4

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

TABLES = ("appetite_rows", "carrier_jurisdiction_status", "underwriting_predicates", "sop_rules")
COLUMNS = ("appetite", "state", "source_confirmed", "authority_type", "authority_rank", "tenant_id")

_INSERT = text(
    "INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code, class_label, "
    "jurisdiction_code, jurisdiction_mode, scope_resolution, appetite, source_chunk_id, "
    "authority_type, authority_rank, state, source_confirmed) VALUES (:id, :t, :car, :lob, "
    "'roofing', 'US-TX', 'explicit_inclusion', 'expanded', :ap, :ch, 'carrier_to_agency', 50, "
    ":state, :conf)"
)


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
        raw = await make_chunk(
            s,
            tenant,
            source,
            doc,
            state="quarantined",
            quarantine_reason="awaiting_human_confirmation",
        )
        ok = await make_chunk(s, tenant, source, doc)  # a confirmed, live level-2 chunk
        row = uuid7()
        await s.execute(
            _INSERT,
            {"id": row, "t": tenant, "car": carrier, "lob": lob, "ap": "declined", "ch": ok,
             "state": "live", "conf": True},
        )  # fmt: skip
    return {"tenant": tenant, "carrier": carrier, "lob": lob, "raw": raw, "ok": ok, "row": row,
            "engines": engines}  # fmt: skip


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("role", ["aravali_tenant", "aravali_global", "aravali_api"])
async def test_no_role_but_the_service_can_update_any_column_of_an_authority_table(
    role: str, table: str, w: dict[str, Any]
) -> None:
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        assert (
            await s.scalar(
                text("SELECT has_any_column_privilege(:r, :t, 'UPDATE')"), {"r": role, "t": table}
            )
            is False
        )


@pytest.mark.parametrize("role", ["aravali_tenant", "aravali_global", "aravali_api"])
async def test_the_columns_that_carry_authority_are_not_updatable(
    role: str, w: dict[str, Any]
) -> None:
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        for col in COLUMNS:
            assert (
                await s.scalar(
                    text("SELECT has_column_privilege(:r, 'appetite_rows', :c, 'UPDATE')"),
                    {"r": role, "c": col},
                )
                is False
            )


async def test_a_confirmed_live_row_cannot_be_edited_by_the_ingest_role(w: dict[str, Any]) -> None:
    # after a human confirmed the chunk, the row's content must not change under them
    with pytest.raises(DBAPIError):
        async with tenant_session(w["engines"][DbRole.TENANT], TenantContext(w["tenant"])) as s:
            await s.execute(
                text("UPDATE appetite_rows SET appetite = 'target' WHERE appetite_row_id = :r"),
                {"r": w["row"]},
            )
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        got = await s.scalar(
            text("SELECT appetite FROM appetite_rows WHERE appetite_row_id = :r"), {"r": w["row"]}
        )
    assert got == "declined"


async def test_the_ingest_role_can_still_insert_a_quarantined_row(w: dict[str, Any]) -> None:
    # the D2 producer runs in the tenant worker (core/hashing/apply.py): insert is needed, update is not
    async with tenant_session(w["engines"][DbRole.TENANT], TenantContext(w["tenant"])) as s:
        await s.execute(
            _INSERT,
            {"id": uuid7(), "t": w["tenant"], "car": w["carrier"], "lob": w["lob"], "ap": "target",
             "ch": w["raw"], "state": "quarantined", "conf": False},
        )  # fmt: skip


@pytest.mark.parametrize("claimed", [False, True])
async def test_the_ingest_role_cannot_insert_a_live_row_on_an_unconfirmed_chunk(
    claimed: bool, w: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError):  # CHECK when it does not claim, foreign key when it lies
        async with tenant_session(w["engines"][DbRole.TENANT], TenantContext(w["tenant"])) as s:
            await s.execute(
                _INSERT,
                {"id": uuid7(), "t": w["tenant"], "car": w["carrier"], "lob": w["lob"],
                 "ap": "target", "ch": w["raw"], "state": "live", "conf": claimed},
            )  # fmt: skip


@pytest.mark.parametrize("role", ["aravali_tenant", "aravali_global", "aravali_api"])
async def test_no_ingest_or_request_role_can_delete_a_fact_row(
    role: str, w: dict[str, Any]
) -> None:
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        assert (
            await s.scalar(
                text("SELECT has_table_privilege(:r, 'appetite_rows', 'DELETE')"), {"r": role}
            )
            is False
        )


async def test_the_request_role_cannot_write_a_fact_row_at_all(w: dict[str, Any]) -> None:
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        assert (
            await s.scalar(
                text("SELECT has_table_privilege('aravali_api', 'appetite_rows', 'INSERT')")
            )
            is False
        )
