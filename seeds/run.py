"""`make seed`: loads reference data as the owner role. Idempotent."""

import asyncio
import csv
from pathlib import Path

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.class_codes import upsert_class_codes
from core.db.repositories.reference import upsert_carriers, upsert_jurisdictions, upsert_lob
from seeds.class_codes import all_class_codes
from seeds.jurisdictions import jurisdiction_rows

CARRIERS = Path(__file__).with_name("carriers.csv")
# owner-confirmed lines (ADR 0027), then the extra lines that are not (docs/verify.md, 2026-12-14)
LOBS = Path(__file__).with_name("lines_of_business.csv")
LOB_EXTRA = Path(__file__).with_name("lines_of_business_extra.csv")


def lob_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return [{"code": r["code"], "name": r["name"]} for r in csv.DictReader(f)]


async def seed() -> int:
    engine = create_engine(get_settings(), DbRole.OWNER)
    rows = jurisdiction_rows()
    try:
        async with plain_session(engine) as session:
            await upsert_jurisdictions(session, rows)
            await upsert_lob(session, lob_rows(LOBS) + lob_rows(LOB_EXTRA))
            await upsert_class_codes(session, all_class_codes())
            with CARRIERS.open(newline="") as f:
                await upsert_carriers(session, list(csv.DictReader(f)))
    finally:
        await engine.dispose()
    return len(rows)


def main() -> None:
    print(f"seeded {asyncio.run(seed())} jurisdictions")


if __name__ == "__main__":
    main()
