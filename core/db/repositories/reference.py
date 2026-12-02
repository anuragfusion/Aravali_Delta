from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# regulator_name is deliberately never written here: it ships NULL until verified (docs/verify.md).
_UPSERT = text(
    """
    INSERT INTO jurisdictions (code, country, name, kind)
    VALUES (:code, :country, :name, :kind)
    ON CONFLICT (code) DO UPDATE SET country = EXCLUDED.country, name = EXCLUDED.name, kind = EXCLUDED.kind
    """
)


async def upsert_jurisdictions(session: AsyncSession, rows: Sequence[dict[str, str]]) -> None:
    await session.execute(_UPSERT, list(rows))
