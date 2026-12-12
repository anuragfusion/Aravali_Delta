"""A confirming crawl's own halt can be released (invariant 3: "an approved release of that same halt").

The halt is raised on unchanged bytes (check_absence_halt), which has no delta: it records only what the
reviewer saw, `absent` and `live`. The release's drift check must compare exactly those, not report the
three counts such a halt never records as drift. Documents are synthetic rows ("Row 7").
"""

from typing import Any
from uuid import UUID

import pytest

from core.config.settings import Settings
from core.ingest import run_ingest
from tests.g2c_release_helpers import edited_document, halt_a_source, later, make_api, one

pytestmark = pytest.mark.integration


async def test_a_confirming_crawls_halt_is_released_and_retires_what_the_reviewer_saw(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.g2c_release_helpers import read_pdf_from
    from tests.ingest_helpers import start_run

    docs = read_pdf_from(monkeypatch)
    h = await halt_a_source(engines, settings, docs, second=edited_document(n_rows=25))
    api = make_api(settings, h.store)
    try:
        first = UUID((await api.decide(h.run)).json()["release_run_id"])
        assert (await run_ingest(h.deps, first)).outcome == "ok"
        crawl = await start_run(
            engines, h.store, tenant=h.tenant, queue=h.queue, source=h.source, data=b"v2"
        )
        halted = await run_ingest(h.deps, crawl, later(2))
        assert halted.outcome == "halted" and "confirming crawl" in (halted.halt_reason or "")
        seen = (await one(engines, "SELECT proposed_diff FROM ingestion_runs WHERE run_id = :r",
                          r=crawl)).proposed_diff  # fmt: skip
        assert set(seen) == {"absent", "live"}  # what such a halt records

        res = await api.decide(crawl)
        assert res.status_code == 202, res.text
        result = await run_ingest(h.deps, UUID(res.json()["release_run_id"]), later(3))
        assert (result.outcome, result.retired) == ("noop", seen["absent"])
        live = await h.chunks("state = 'live'")
        assert len(live) == seen["live"] - seen["absent"]
        assert all(c.pending_retire_count == 0 for c in live)
    finally:
        await api.aclose()
