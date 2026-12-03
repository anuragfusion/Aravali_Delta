"""The two rows the corpus seed needs: a carrier and a GLOBAL source, each created once."""

from typing import Any

import pytest

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.reference import upsert_carrier
from core.db.repositories.sources import upsert_source

pytestmark = pytest.mark.integration


async def test_a_carrier_and_a_source_are_created_once_and_found_again(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        c1 = await upsert_carrier(s, "seed-test-carrier", "US")
        c2 = await upsert_carrier(s, "seed-test-carrier", "US")
        s1, new1 = await upsert_source(
            s, "GLOBAL", "https://example.test/a.pdf", "carrier_site", c1
        )
        s2, new2 = await upsert_source(
            s, "GLOBAL", "https://example.test/a.pdf", "carrier_site", c1
        )
        other, new3 = await upsert_source(
            s, "GLOBAL", "https://example.test/b.pdf", "carrier_site", c1
        )
    assert c1 == c2
    assert (s1, new1, new2, new3) == (s2, True, False, True) and other != s1
