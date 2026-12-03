from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.reference import Jur, Reference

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


async def fetch_reference(session: AsyncSession) -> Reference:
    """Jurisdictions and the per-line private-market values. A NULL stays NULL (invariant 17)."""
    jurs = await session.execute(text("SELECT code, country, name, kind FROM jurisdictions"))
    rules = await session.execute(
        text("SELECT jurisdiction_code, lob_code, private_market FROM jurisdiction_line_rules")
    )
    return Reference(
        tuple(Jur(*r) for r in jurs),
        {(r[0], r[1]): r[2] for r in rules},
    )


async def fetch_carrier_country(session: AsyncSession, carrier_id: UUID) -> str | None:
    row = (
        await session.execute(
            text("SELECT country FROM carriers WHERE carrier_id = :c"), {"c": carrier_id}
        )
    ).first()
    return None if row is None else str(row[0])
