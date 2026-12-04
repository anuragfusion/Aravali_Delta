from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import DocumentRow, NewDocument


async def fetch_latest_document(session: AsyncSession, source_id: UUID) -> DocumentRow | None:
    row = (
        await session.execute(
            text(
                "SELECT document_id, raw_hash, content_hash, revision FROM documents "
                "WHERE source_id = :s AND superseded_by IS NULL "
                "ORDER BY revision DESC LIMIT 1"
            ),
            {"s": source_id},
        )
    ).first()
    return None if row is None else DocumentRow(*row)


async def insert_document(session: AsyncSession, doc: NewDocument) -> None:
    await session.execute(
        text(
            "INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, "
            "revision, fetched_at, can_express_decline) VALUES (:d, :t, :s, :r, :c, :v, :n, :x)"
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
        },
    )


async def touch_supersede_document(session: AsyncSession, old: UUID, new: UUID) -> None:
    await session.execute(
        text("UPDATE documents SET superseded_by = :n WHERE document_id = :o"), {"o": old, "n": new}
    )
