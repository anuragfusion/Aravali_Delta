"""Offboarding SQL (docs/13 "Deletion"). Table names come from ERASE_ORDER, a constant: never from input."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7

# docs/13 order, plus tenant_models (ADR 0011). The FKs do not cascade, so the order is load-bearing.
ERASE_ORDER: tuple[str, ...] = (
    "feedback_events", "captured_interactions", "query_traces", "llm_spend",
    "submission_profiles", "submissions", "clients", "sop_rules", "underwriting_predicates",
    "appetite_rows", "carrier_jurisdiction_status", "vector_store", "chunk_ledger", "documents",
    "ingestion_runs", "crawl_attempts", "sources_registry", "tenant_carrier_appointments",
    "tenant_jurisdictions", "tenant_users", "business_units", "tenant_group_sharing",
    "tenant_group_members", "corpus_epochs", "virtual_keys", "tenant_models",
    "page_readings",  # GLOBAL only by CHECK (ADR 0056): never a tenant's row; listed so none is ever missed
)  # fmt: skip


async def fetch_tenant_row(session: AsyncSession, tenant_id: str) -> tuple[str, str | None] | None:
    """(status, kms_key_id), or None when there is no such tenant."""
    row = (
        await session.execute(
            text("SELECT status, kms_key_id FROM tenants WHERE tenant_id = :t"), {"t": tenant_id}
        )
    ).first()
    return None if row is None else (row[0], row[1])


async def touch_tenant_status(session: AsyncSession, tenant_id: str, status: str) -> None:
    await session.execute(
        text("UPDATE tenants SET status = :s WHERE tenant_id = :t"), {"s": status, "t": tenant_id}
    )


async def fetch_table_count(session: AsyncSession, table: str, tenant_id: str) -> int:
    assert table in ERASE_ORDER, table
    q = text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t")  # noqa: S608 - constant name
    return int((await session.execute(q, {"t": tenant_id})).scalar_one())


async def delete_tenant_rows(session: AsyncSession, table: str, tenant_id: str) -> int:
    assert table in ERASE_ORDER, table
    q = text(f"DELETE FROM {table} WHERE tenant_id = :t")  # noqa: S608 - constant name
    return int((await session.execute(q, {"t": tenant_id})).rowcount)  # type: ignore[attr-defined]


async def delete_tenant_row(session: AsyncSession, tenant_id: str) -> int:
    res = await session.execute(text("DELETE FROM tenants WHERE tenant_id = :t"), {"t": tenant_id})
    return int(res.rowcount)  # type: ignore[attr-defined]


async def insert_audit_receipt(  # noqa: PLR0913
    session: AsyncSession, tenant_id: str, actor: str, action: str, store: str | None,
    detail: dict[str, Any],
) -> None:  # fmt: skip
    await session.execute(
        text(
            "INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at) "
            "VALUES (:id, :t, :a, :act, :s, CAST(:d AS jsonb), clock_timestamp())"
        ),
        {
            "id": uuid7(), "t": tenant_id, "a": actor, "act": action, "s": store,
            "d": __import__("json").dumps(detail),
        },
    )  # fmt: skip


async def fetch_is_offboarded_id(session: AsyncSession, tenant_id: str) -> bool:
    """True when audit_log holds a completed offboarding of this id: the id is retired for good."""
    q = text(
        "SELECT 1 FROM audit_log WHERE tenant_id = :t AND action = 'tenant.offboarded' LIMIT 1"
    )
    return (await session.execute(q, {"t": tenant_id})).first() is not None


async def insert_tenant(
    session: AsyncSession, tenant_id: str, name: str, country: str | None, kms_key_id: str
) -> None:
    await session.execute(
        text(
            "INSERT INTO tenants (tenant_id, name, country, status, kms_key_id, onboarded_at) "
            "VALUES (:t, :n, :c, 'active', :k, now())"
        ),
        {"t": tenant_id, "n": name, "c": country, "k": kms_key_id},
    )
    await session.execute(
        text(
            "INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES (CAST(:t AS text), :t, 0)"
        ),
        {"t": tenant_id},
    )
