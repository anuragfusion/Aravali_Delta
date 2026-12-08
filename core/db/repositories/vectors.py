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


async def fetch_vector_copy(session: AsyncSession, chunk_id: UUID) -> tuple[str, Embedding] | None:
    """A chunk's vector as stored, and the model that made it: to carry onto its next revision."""
    row = (
        await session.execute(
            text(
                "SELECT embedding::text, embedding_model, embedding_version FROM vector_store "
                "WHERE chunk_id = :c"
            ),
            {"c": chunk_id},
        )
    ).first()
    return None if row is None else (row[0], Embedding(row[1], row[2]))


async def insert_vector_copy(  # noqa: PLR0913 - one vector row, every part by name
    session: AsyncSession,
    chunk_id: UUID,
    vector: str,
    embedding: Embedding,
    lexical: str,
    epoch: int,
) -> None:
    """A carried vector: the same numbers and the same model, never re-embedded (the text is the same).
    The metadata is built from the NEW ledger row, so it carries the new enrichment."""
    await session.execute(
        text("SELECT write_chunk_vector(:c, :v, :m, :ver, :lex, :ep)"),
        {"c": chunk_id, "v": vector, "m": embedding.model, "ver": embedding.version,
         "lex": lexical, "ep": epoch},
    )  # fmt: skip
