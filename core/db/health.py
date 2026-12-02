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
