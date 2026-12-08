"""Row factories for integration and isolation tests (raw SQL, run as the service role).

All text is obviously synthetic ("test chunk"). No carrier appetite content is invented here:
these rows exist to test the database's rules, not to look like a corpus (CLAUDE.md §8).
"""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7

GLOBAL = "GLOBAL"


def new_tenant_id() -> str:
    return f"agy_{uuid4().hex[:12]}"


def utcnow() -> datetime:
    return datetime.now(UTC)


async def make_tenant(s: AsyncSession, tenant_id: str | None = None) -> str:
    if tenant_id is None:
        tenant_id = new_tenant_id()
    await s.execute(
        text(
            "INSERT INTO tenants (tenant_id, name, country, status, onboarded_at) "
            "VALUES (:t, :n, 'US', 'active', now())"
        ),
        {"t": tenant_id, "n": f"name-{tenant_id}"},
    )
    return tenant_id


async def make_carrier(s: AsyncSession) -> UUID:
    carrier_id = uuid7()
    await s.execute(
        text("INSERT INTO carriers (carrier_id, name, country) VALUES (:c, 'carrier-A', 'US')"),
        {"c": carrier_id},
    )
    return carrier_id


async def make_source(
    s: AsyncSession, tenant_id: str, source_type: str = "upload", carrier_id: UUID | None = None
) -> UUID:
    source_id = uuid7()
    await s.execute(
        text(
            "INSERT INTO sources_registry (source_id, tenant_id, source_type, carrier_id, status) "
            "VALUES (:s, :t, :ty, :c, 'active')"
        ),
        {"s": source_id, "t": tenant_id, "ty": source_type, "c": carrier_id},
    )
    return source_id


async def make_document(s: AsyncSession, tenant_id: str, source_id: UUID) -> UUID:
    """Bytes unique per document: the same bytes live under two sources is refused (0029)."""
    document_id = uuid7()
    await s.execute(
        text(
            "INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, "
            "revision, fetched_at) VALUES (:d, :t, :s, :rh, 'c', 1, now())"
        ),
        {"d": document_id, "t": tenant_id, "s": source_id, "rh": f"r-{document_id}"},
    )
    return document_id


_INSERT_CHUNK = text(
    """
            INSERT INTO chunk_ledger (chunk_id, tenant_id, lineage_id, source_id,
              first_document_id, last_seen_document_id, chunk_hash, stable_path, display_path,
              ordinal, slot_key, text, token_count, chunk_kind, jurisdictions, jurisdiction_mode,
              authority_type, authority_rank, state, quarantine_reason, retired_at,
              parser_version, normaliser_version, first_seen_at, last_seen_at, confirmed_by, confirmed_at,
              provenance, page_start)
            VALUES (:chunk_id, :tenant_id, :lineage_id, :source_id, :doc, :doc, 'h', 'p', 'p', 0,
              :slot_key, :text, 2, :chunk_kind, CAST(:jurisdictions AS text[]), :mode,
              :authority_type, :authority_rank, :state, :quarantine_reason, :retired_at,
              'p1', 'n1', now(), now(), :confirmed_by,
              CASE WHEN CAST(:confirmed_by AS text) IS NULL THEN NULL ELSE now() END,
              CAST(:provenance AS jsonb), :page_start)
    """
)


async def make_chunk(
    s: AsyncSession, tenant_id: str, source_id: UUID, document_id: UUID, **over: Any
) -> UUID:
    """A live, determined-mode chunk by default. Override any column to test a constraint."""
    is_global = tenant_id == GLOBAL
    row: dict[str, Any] = {
        "chunk_id": uuid7(),
        "tenant_id": tenant_id,
        "lineage_id": uuid7(),
        "source_id": source_id,
        "doc": document_id,
        "slot_key": f"slot-{uuid4().hex}",
        "state": "live",
        "mode": "explicit_inclusion",
        "jurisdictions": ["US-TX"],
        "authority_type": "carrier_published" if is_global else "carrier_to_agency",
        "authority_rank": 10 if is_global else 50,
        "retired_at": None,
        "quarantine_reason": None,
        "chunk_kind": "prose",
        "confirmed_by": None,
        "provenance": {},
        "text": "test chunk",
        "page_start": None,
    }
    row.update(over)
    row["provenance"] = json.dumps(row["provenance"])
    if row["authority_type"] == "carrier_to_agency" and row["state"] == "live":
        row.setdefault("confirmed_by", None)
        row["confirmed_by"] = (
            row["confirmed_by"] or "reviewer-test"
        )  # a live level-2 chunk is confirmed
    await s.execute(_INSERT_CHUNK, row)
    return row["chunk_id"]  # type: ignore[no-any-return]


async def make_chain(s: AsyncSession, tenant_id: str) -> tuple[UUID, UUID, UUID]:
    """source -> document -> live chunk, for one tenant. Returns (source, document, chunk)."""
    source = await make_source(s, tenant_id)
    document = await make_document(s, tenant_id, source)
    chunk = await make_chunk(s, tenant_id, source, document)
    return source, document, chunk
