"""A real carrier guide through the whole job, with the real parser. Skipped if the sample is absent.

These assertions describe what the system does TODAY, so a change to it fails here and forces the
test (and the reader) to be updated, instead of a green test hiding a degraded result.
"""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest
from core.models.runs import Queue
from tests.factories import make_carrier, make_source
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run

pytestmark = pytest.mark.integration
SAMPLE = Path("tests/fixtures/samples/chubb-small-business-appetite-guide-2024.pdf")


async def ingest_sample(
    engines: Any, settings: Settings, with_carrier: bool
) -> tuple[Any, Any, CountingClassifier]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s) if with_carrier else None  # make_carrier: country 'US'
        source = await make_source(s, "GLOBAL", "carrier_site", carrier)
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(
        engines, store, tenant="GLOBAL", queue=Queue.GLOBAL, source=source, data=SAMPLE.read_bytes()
    )
    result = await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    return result, source, gw


async def rows(engines: Any, sql: str, source: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), {"s": source})).all())


@pytest.mark.skipif(
    not SAMPLE.exists(), reason="sample guide not downloaded (ops/fetch_samples.py)"
)
async def test_a_source_with_no_carrier_has_no_country_so_no_state_abbreviation_is_read(
    engines: Any, settings: Settings
) -> None:
    result, source, gw = await ingest_sample(engines, settings, with_carrier=False)
    assert result.outcome == "ok" and result.inserted > 50
    (row,) = await rows(
        engines,
        "SELECT count(*) FILTER (WHERE provenance ? 'country'),"
        " count(*) FILTER (WHERE jurisdiction_mode = 'explicit_inclusion'),"
        " count(*) FILTER (WHERE state = 'quarantined'),"
        " count(*) FILTER (WHERE state = 'live'), count(*) FROM chunk_ledger WHERE source_id = :s",
        source,
    )
    with_country, abbreviations_read, quarantined, live, total = row
    # no country means abbreviations are not read: the degraded result is on the record
    assert with_country == 0
    assert abbreviations_read == 0
    assert quarantined == 0 and live == total  # enriched, not failed: unknown is a determined value
    assert sum(gw.calls) == total


@pytest.mark.skipif(
    not SAMPLE.exists(), reason="sample guide not downloaded (ops/fetch_samples.py)"
)
async def test_a_source_with_a_carrier_gets_the_carriers_country_on_every_chunk(
    engines: Any, settings: Settings
) -> None:
    result, source, _ = await ingest_sample(engines, settings, with_carrier=True)
    assert result.outcome == "ok"
    (row,) = await rows(
        engines,
        "SELECT count(*), count(*) FILTER (WHERE provenance->'country'->>'value' = 'US')"
        " FROM chunk_ledger WHERE source_id = :s",
        source,
    )
    assert row[0] == row[1] and row[0] > 50
