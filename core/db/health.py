from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from core.db.session import plain_session


async def fetch_db_ok(engine: AsyncEngine) -> bool:
    """True when the database answers. Used by /readyz."""
    try:
        async with plain_session(engine) as session:
            await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        return False
    return True


# What `make seed` fills (seeds/run.py). Empty means the database was migrated and never seeded.
REFERENCE_TABLES = ("jurisdictions", "lines_of_business")


async def fetch_empty_reference_tables(
    engine: AsyncEngine, tables: tuple[str, ...] = REFERENCE_TABLES
) -> list[str]:
    """The reference tables with no rows. Table names are code constants, never request input."""
    empty: list[str] = []
    async with plain_session(engine) as session:
        for table in tables:
            if await session.scalar(text(f"SELECT NOT EXISTS (SELECT 1 FROM {table})")):  # noqa: S608
                empty.append(table)
    return empty
