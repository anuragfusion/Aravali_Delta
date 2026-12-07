"""The read feeds of Phase G2c: what changed since a time, the document ledger, the runs."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from core.db import AsyncEngine, AsyncSession, plain_session, tenant_session
from core.db.repositories.changes import fetch_changes_page
from core.db.repositories.documents import fetch_documents_page, fetch_global_source_carriers
from core.db.repositories.jobs import fetch_runs_page
from core.models.changes import Listing, Page, decode_cursor, make_page
from core.models.context import TenantContext


@dataclass(frozen=True)
class ChangeQuery:
    since: datetime
    carrier_ids: list[UUID] | None = None
    tenant_id: str | None = None  # service callers only: an agency's tenant is its session's
    cursor: str | None = None
    limit: int = 50


def _side(appetite: str | None) -> dict[str, str] | None:
    return None if appetite is None else {"appetite": appetite}


def shape(row: dict[str, Any]) -> dict[str, Any]:
    """Raw before and after, and the citation of the chunk the change was read from (invariant 11)."""
    return {
        "tenant_id": row["tenant_id"],
        "carrier_id": row["carrier_id"],
        "lob_code": row["lob_code"],
        "class_label": row["class_label"],
        "jurisdiction_code": row["jurisdiction_code"],
        "jurisdiction_mode": row["jurisdiction_mode"],  # a NULL code is never "all states" (inv. 2)
        "before": _side(row["before_v"]),
        "after": _side(row["after_v"]),
        "source_chunk_id": row["source_chunk_id"],
        "document_id": row["document_id"],
        "changed_at": row["changed_at"],
        "citation": {
            "source_id": row["source_id"],
            "document_id": row["document_id"],
            "page": row["page_start"],
        },
        "_row_id": row["appetite_row_id"],
    }


async def list_changes(session: AsyncSession, q: ChangeQuery) -> Page:
    rows = await fetch_changes_page(
        session,
        since=q.since,
        carrier_ids=q.carrier_ids,
        tenant_id=q.tenant_id,
        after=decode_cursor(q.cursor),
        limit=q.limit + 1,
    )
    return make_page([shape(r) for r in rows], q.limit, "changed_at", "_row_id")


async def list_documents(
    session: AsyncSession, q: Listing, global_carriers: dict[UUID, UUID] | None = None
) -> Page:
    rows = await fetch_documents_page(
        session,
        source_id=q.source_id,
        carrier_id=q.carrier_id,
        tenant_id=q.tenant_id,
        after=decode_cursor(q.cursor),
        limit=q.limit + 1,
        global_carriers=global_carriers,
    )
    return make_page(rows, q.limit, "fetched_at", "document_id")


async def list_jobs(session: AsyncSession, q: Listing) -> Page:
    rows = await fetch_runs_page(
        session, q.source_id, q.outcome, decode_cursor(q.cursor), q.limit + 1
    )
    return make_page(rows, q.limit, "created_at", "run_id")


async def list_documents_for(
    engine: AsyncEngine, service_engine: AsyncEngine, ctx: TenantContext, q: Listing
) -> Page:
    """An agency's view: its own documents and GLOBAL's, by row-level security."""
    async with plain_session(service_engine) as s:
        carriers = await fetch_global_source_carriers(s)
    async with tenant_session(engine, ctx) as s:
        return await list_documents(s, q, carriers)
