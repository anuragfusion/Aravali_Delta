from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.class_codes import fetch_class_code, upsert_class_codes
from seeds.class_codes import all_class_codes

pytestmark = pytest.mark.integration


async def test_seeding_twice_is_the_same_rows_and_a_code_reads_back_with_its_source(
    engines: Any,
) -> None:
    rows = all_class_codes()
    async with plain_session(engines[DbRole.OWNER]) as s:
        await upsert_class_codes(s, rows)
        await upsert_class_codes(s, rows)
        total = await s.scalar(text("SELECT count(*) FROM class_codes"))
        naics = await fetch_class_code(s, "NAICS", "238160")
        sic = await fetch_class_code(s, "SIC", "0100")
    assert total == len(rows)
    assert naics is not None and naics["system_version"] == "2022"
    assert naics["source"] == "census_naics" and naics["source_url"] and naics["fetched_at"]
    assert sic is not None and sic["system_version"] is None
