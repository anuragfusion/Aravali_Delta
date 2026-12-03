from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import Embedding, VectorInput


async def delete_vectors(session: AsyncSession, chunk_ids: list[UUID]) -> None:
    """A vector row is a rebuildable projection, so removing it is allowed. It MUST happen in the
    same transaction BEFORE a chunk leaves `live`: the database refuses the other order."""
    await session.execute(
        text("DELETE FROM vector_store WHERE chunk_id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": chunk_ids},
    )


def vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.8g}" for v in values) + "]"


async def insert_vectors(
    session: AsyncSession,
    rows: Sequence[tuple[UUID, VectorInput]],
    embedding: Embedding,
    epoch: int,
) -> None:
    """One vector row per chunk, built by the database from the LEDGER row (migration 0021), so the
    metadata cannot differ from the chunk it describes. Raises if a chunk is missing."""
    for chunk_id, vec in rows:
        await session.execute(
            text("SELECT write_chunk_vector(:c, :v, :m, :ver, :lex, :ep)"),
            {
                "c": chunk_id,
                "v": vector_literal(vec.embedding),
                "m": embedding.model,
                "ver": embedding.version,
                "lex": vec.lexical,
                "ep": epoch,
            },
        )
