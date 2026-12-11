import json
from dataclasses import asdict
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import DocumentRow, NewDocument


async def fetch_latest_document(session: AsyncSession, source_id: UUID) -> DocumentRow | None:
    row = (
        await session.execute(
            text(
                "SELECT document_id, raw_hash, content_hash, revision, row_count FROM documents "
                "WHERE source_id = :s AND superseded_by IS NULL "
                "ORDER BY revision DESC LIMIT 1"
            ),
            {"s": source_id},
        )
    ).first()
    return None if row is None else DocumentRow(*row)


async def fetch_document_raw_hash(session: AsyncSession, document_id: UUID) -> str | None:
    found = await session.scalar(
        text("SELECT raw_hash FROM documents WHERE document_id = :d"), {"d": document_id}
    )
    return None if found is None else str(found)


async def fetch_live_copy_elsewhere(
    session: AsyncSession, tenant_id: str, raw_hash: str, source_id: UUID
) -> UUID | None:
    """The other source of this tenant whose live document has these exact bytes, if any (0029)."""
    found = await session.scalar(
        text(
            "SELECT source_id FROM documents WHERE tenant_id = :t AND raw_hash = :r"
            " AND superseded_by IS NULL AND source_id <> :s LIMIT 1"
        ),
        {"t": tenant_id, "r": raw_hash, "s": source_id},
    )
    return None if found is None else UUID(str(found))


async def insert_document(session: AsyncSession, doc: NewDocument) -> None:
    await session.execute(
        text(
            "INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, "
            "revision, fetched_at, can_express_decline, shapes, row_count) "
            "VALUES (:d, :t, :s, :r, :c, :v, :n, :x, CAST(:sh AS jsonb), :rc)"
        ),
        {
            "d": doc.document_id,
            "t": doc.tenant_id,
            "s": doc.source_id,
            "r": doc.raw_hash,
            "c": doc.content_hash,
            "v": doc.revision,
            "n": doc.now,
            "x": doc.can_express_decline,
            "sh": _shapes_json(doc.shapes),
            "rc": doc.row_count,
        },
    )


async def touch_supersede_document(session: AsyncSession, old: UUID, new: UUID) -> None:
    await session.execute(
        text("UPDATE documents SET superseded_by = :n WHERE document_id = :o"), {"o": old, "n": new}
    )


def _shapes_json(shapes: Any) -> str | None:
    """No shapes recorded is NULL, never `[]`: an empty list would read as "no page" (invariant 17)."""
    return json.dumps([asdict(s) for s in shapes]) if shapes else None


async def touch_document_read(
    session: AsyncSession, document_id: UUID, decline: bool | None, shapes: Any, row_count: int
) -> None:
    """A re-baseline keeps its document and records only what the new reading computes (0030, 0036)."""
    await session.execute(
        text(
            "UPDATE documents SET can_express_decline = :v, shapes = CAST(:sh AS jsonb), "
            "row_count = :rc WHERE document_id = :d"
        ),
        {"d": document_id, "v": decline, "sh": _shapes_json(shapes), "rc": row_count},
    )


async def fetch_documents_page(  # noqa: PLR0913 - one filter per query parameter
    session: AsyncSession,
    *,
    source_id: UUID | None,
    carrier_id: UUID | None,
    tenant_id: str | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
    global_carriers: dict[UUID, UUID] | None = None,
) -> list[dict[str, Any]]:
    """Document ledger rows, oldest first by (fetched_at, document_id), with chunk counts by state
    for the chunks each document introduced. An agency session cannot read GLOBAL sources
    (operations data), so their carriers come in as `global_carriers`: source id to carrier id. No hashes, no storage key, no chunk text. Which
    tenants' rows are visible is the session's business (RLS), not this query's."""
    where: list[str] = ["true"]
    p: dict[str, Any] = {"n": limit}
    for clause, name, value in (
        ("d.source_id = :s", "s", source_id),
        ("COALESCE(s.carrier_id, g.carrier_id) = :c", "c", carrier_id),
        ("d.tenant_id = :t", "t", tenant_id),
    ):
        if value is not None:
            where.append(clause)
            p[name] = value
    if after is not None:
        where.append("(d.fetched_at, d.document_id) > (:at, :ai)")
        p["at"], p["ai"] = after
    p["gs"], p["gc"] = list(global_carriers or {}), list((global_carriers or {}).values())
    sql = (
        "WITH gs(source_id, carrier_id) AS (SELECT * FROM unnest(CAST(:gs AS uuid[]), "
        "CAST(:gc AS uuid[]))) "
        "SELECT d.document_id, d.source_id, COALESCE(s.carrier_id, g.carrier_id) AS carrier_id, "
        "d.revision, d.fetched_at, "  # noqa: S608
        "d.effective_date, d.superseded_by, d.can_express_decline, "
        "(SELECT count(*) FROM chunk_ledger c WHERE c.first_document_id = d.document_id "
        "AND c.state = 'live') AS live, "
        "(SELECT count(*) FROM chunk_ledger c WHERE c.first_document_id = d.document_id "
        "AND c.state = 'retired') AS retired, "
        "(SELECT count(*) FROM chunk_ledger c WHERE c.first_document_id = d.document_id "
        "AND c.state = 'quarantined') AS quarantined "
        "FROM documents d LEFT JOIN sources_registry s ON s.source_id = d.source_id "
        "LEFT JOIN gs g ON g.source_id = d.source_id "
        f"WHERE {' AND '.join(where)} ORDER BY d.fetched_at, d.document_id LIMIT :n"
    )
    return [dict(r._mapping) for r in await session.execute(text(sql), p)]


async def fetch_global_source_carriers(session: AsyncSession) -> dict[UUID, UUID]:
    """GLOBAL source id to carrier id. Read with the service role on behalf of an agency read of
    the document ledger: a carrier id is not the portal URL or credentials that make GLOBAL
    sources operations data."""
    rows = await session.execute(
        text(
            "SELECT source_id, carrier_id FROM sources_registry "
            "WHERE tenant_id = 'GLOBAL' AND carrier_id IS NOT NULL"
        )
    )
    return {r[0]: r[1] for r in rows}


async def fetch_document_source(session: AsyncSession, document_id: UUID) -> UUID | None:
    found = await session.scalar(
        text("SELECT source_id FROM documents WHERE document_id = :d"), {"d": document_id}
    )
    return None if found is None else UUID(str(found))


async def fetch_silent_documents(session: AsyncSession) -> list[UUID]:
    """GLOBAL live documents with no live appetite row from a LIVE chunk they last saw (a row stays
    `live` after its chunk retires, ADR 0029: such a row is not the document speaking)."""
    rows = await session.scalars(
        text(
            "SELECT d.document_id FROM documents d WHERE d.tenant_id = 'GLOBAL' "
            "AND d.superseded_by IS NULL AND NOT EXISTS ("
            "SELECT 1 FROM appetite_rows a JOIN chunk_ledger c "
            "ON c.chunk_id = a.source_chunk_id AND c.tenant_id = a.tenant_id "
            "WHERE a.tenant_id = d.tenant_id AND a.state = 'live' AND c.state = 'live' "
            "AND c.last_seen_document_id = d.document_id) "
            "ORDER BY d.document_id"
        )
    )
    return [UUID(str(r)) for r in rows]
