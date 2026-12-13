"""ADR 0056 end to end on a real carrier PDF, the structure reader faked (no network): reading chunks are
stored beside today's, carry no states of their own (ruling R1), the parser version carries the reader
version (R4), readings are cached, and a re-derivation finds nothing changed without asking a model.
Skipped if the sample is absent."""

import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import IngestDeps, run_ingest
from core.models.runs import Queue
from core.parsing.structure_schema import OutlineReading
from core.rederive import rederive_diff
from tests.factories import make_carrier, make_source
from tests.ingest_helpers import CountingClassifier, MemStore, start_run

pytestmark = pytest.mark.integration
SAMPLE = Path("tests/fixtures/samples/arch-wholesale-appetite-guide.pdf")


class Reader(CountingClassifier):
    """Reads every page as one paragraph: its first run. Valid by construction, so it is kept."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    async def llm_read_page(
        self, system: str, data: str, schema: Any, scope: Any, images: Any = ()
    ) -> Any:
        self.reads += 1
        if schema is OutlineReading:
            return OutlineReading()
        first = re.search(r"^(T\d+) ", data, re.M)
        return schema.model_validate(
            {"paragraphs": [{"parent": None, "runs": [first.group(1)]}] if first else []}
        )


async def rows(engines: Any, sql: str, **params: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), params)).all())


@pytest.mark.skipif(
    not SAMPLE.exists(), reason="sample guide not downloaded (ops/fetch_samples.py)"
)
async def test_reading_chunks_sit_beside_todays_and_a_rederivation_asks_no_model(
    engines: Any, settings: Settings
) -> None:
    on = settings.model_copy(update={"structure_reading_enabled": True, "structure_reads": 2})
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, "GLOBAL", "carrier_site", await make_carrier(s))
    store, gw = MemStore(), Reader()
    run = await start_run(engines, store, tenant="GLOBAL", queue=Queue.GLOBAL, source=source,
                          data=SAMPLE.read_bytes())  # fmt: skip
    result = await run_ingest(IngestDeps(Queue.GLOBAL, engines[DbRole.GLOBAL], gw, store, on), run)
    assert result.outcome == "ok"
    counted = await rows(
        engines,
        "SELECT count(*) FILTER (WHERE slot_key LIKE 'reading|%'), count(*) FILTER (WHERE slot_key NOT LIKE"
        " 'reading|%') FROM chunk_ledger WHERE source_id = :s AND state = 'live'",
        s=source,
    )
    reading, today = counted[0]
    assert reading > 0 and today > 0
    modes = await rows(engines, "SELECT DISTINCT jurisdiction_mode, cardinality(jurisdictions) FROM chunk_ledger"
                       " WHERE source_id = :s AND slot_key LIKE 'reading|%'", s=source)  # fmt: skip
    assert modes == [("unknown", 0)]  # no title names states here, and no reading sets any
    (version,) = (
        await rows(engines, "SELECT parser_version FROM ingestion_runs WHERE run_id = :r", r=run)
    )[0]
    assert re.search(
        r"\+r[0-9a-f]{12}\.f\d+$", version
    )  # the reader version and the reading-chunk format
    reads = gw.reads
    assert (await rows(engines, "SELECT count(*) FROM page_readings"))[0][0] >= reads
    again = await rederive_diff(engines[DbRole.SERVICE], store, on, run)
    assert gw.reads == reads  # cached readings only
    assert again.counts["to_embed"] == again.counts["replaced"] == again.counts["absent"] == 0
    assert again.parser_version == version
