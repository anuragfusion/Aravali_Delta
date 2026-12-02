"""`make seed`: loads reference data as the owner role. Idempotent."""

import asyncio

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.reference import upsert_jurisdictions
from seeds.jurisdictions import jurisdiction_rows


async def seed() -> int:
    engine = create_engine(get_settings(), DbRole.OWNER)
    rows = jurisdiction_rows()
    try:
        async with plain_session(engine) as session:
            await upsert_jurisdictions(session, rows)
    finally:
        await engine.dispose()
    return len(rows)


def main() -> None:
    print(f"seeded {asyncio.run(seed())} jurisdictions")


if __name__ == "__main__":
    main()
