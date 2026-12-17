from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7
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


async def fetch_carrier_name(session: AsyncSession, carrier_id: UUID) -> str | None:
    name = await session.scalar(
        text("SELECT name FROM carriers WHERE carrier_id = :c"), {"c": carrier_id}
    )
    return None if name is None else str(name)


async def upsert_lob(session: AsyncSession, rows: Sequence[dict[str, str]]) -> None:
    await session.execute(
        text(
            "INSERT INTO lines_of_business (lob_code, name) VALUES (:code, :name) "
            "ON CONFLICT (lob_code) DO UPDATE SET name = EXCLUDED.name"
        ),
        list(rows),
    )


async def fetch_lob_names(session: AsyncSession) -> dict[str, str]:
    return {
        str(r[0]): str(r[1])
        for r in await session.execute(text("SELECT lob_code, name FROM lines_of_business"))
    }


async def upsert_carrier(session: AsyncSession, name: str, country: str) -> UUID:
    """One carrier per (name, country): found if it exists, created if not."""
    found = await session.scalar(
        text("SELECT carrier_id FROM carriers WHERE name = :n AND country = :c"),
        {"n": name, "c": country},
    )
    if found is not None:
        return UUID(str(found))
    carrier_id = uuid7()
    await session.execute(
        text("INSERT INTO carriers (carrier_id, name, country) VALUES (:i, :n, :c)"),
        {"i": carrier_id, "n": name, "c": country},
    )
    return carrier_id


async def upsert_carriers(session: AsyncSession, rows: list[dict[str, str]]) -> None:
    """seeds/carriers.csv: name, country, aliases (';'-separated). The aliases are the seed's; an
    empty list is NULL (migration 0033)."""
    for r in rows:
        cid = await upsert_carrier(session, r["name"], r["country"])
        aliases = [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()]
        await session.execute(
            text("UPDATE carriers SET aliases = :a WHERE carrier_id = :i"),
            {"a": aliases or None, "i": cid},
        )
