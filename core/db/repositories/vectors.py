from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def delete_vectors(session: AsyncSession, chunk_ids: list[UUID]) -> None:
    """A vector row is a rebuildable projection, so removing it is allowed. It MUST happen in the
    same transaction BEFORE a chunk leaves `live`: the database refuses the other order."""
    await session.execute(
        text("DELETE FROM vector_store WHERE chunk_id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": chunk_ids},
    )
