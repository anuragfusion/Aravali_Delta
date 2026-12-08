"""`make seed`: loads reference data as the owner role. Idempotent."""

import asyncio
import csv
from pathlib import Path

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.reference import upsert_carriers, upsert_jurisdictions, upsert_lob
from core.enrichment.wording import LOB_NAMES
from seeds.jurisdictions import jurisdiction_rows

CARRIERS = Path(__file__).with_name("carriers.csv")


async def seed() -> int:
    engine = create_engine(get_settings(), DbRole.OWNER)
    rows = jurisdiction_rows()
    try:
        async with plain_session(engine) as session:
            await upsert_jurisdictions(session, rows)
            await upsert_lob(session, [{"code": k, "name": v} for k, v in LOB_NAMES.items()])
            with CARRIERS.open(newline="") as f:
                await upsert_carriers(session, list(csv.DictReader(f)))
    finally:
        await engine.dispose()
    return len(rows)


def main() -> None:
    print(f"seeded {asyncio.run(seed())} jurisdictions")


if __name__ == "__main__":
    main()
