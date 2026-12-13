"""Reader section chunks in live ingest (ADR 0053), on the REAL Arch wholesale guide and its REAL
recorded reply (replayed: no model is called). Codes are TEST codes read from the reference table,
confirmed the way a person does it; they say nothing about what the document means."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment import reader_ingest
from core.ingest import run_ingest
from core.ingest_trigger import start_re_enrich, start_rebaseline
from tests.g2c_release_helpers import Enqueued, q
from tests.integration.test_reader_ingest import (
    ARCH,
    PATTERN,
    World,
    captured,
    lob_entries,
    world,
)

pytestmark = pytest.mark.integration
# the recorded reply has 12 sections (6 on page 2, 6 on page 3); 10 have a verified class. The two
# without (p3: "Broad range of sectors ...", "Large to mid-sized hospitals ...") give no chunk.
SECTIONS = 10


@pytest.fixture(autouse=True)
def _samples() -> None:
    if not (ARCH.exists() and PATTERN.exists()):
        pytest.skip("sample guides not downloaded (ops/fetch_samples.py)")


async def sections(w: World) -> list[Any]:
    return await q(
        w.engines,
        "SELECT c.chunk_id, c.slot_key, c.chunk_hash, c.text, c.chunk_kind, c.page_start, c.state, "
        "c.first_document_id, (SELECT count(*) FROM vector_store v WHERE v.chunk_id = c.chunk_id) "
        "AS vectors FROM chunk_ledger c WHERE c.source_id = :s AND c.state = 'live' "
        "AND c.slot_key LIKE 'Reader section > %' ORDER BY c.slot_key",
        s=w.source,
    )


async def test_arch_gets_one_cited_embedded_list_chunk_per_section_with_a_verified_class(
    engines: Any, settings: Settings
) -> None:
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    got = await sections(w)
    for r in got:  # shown with -s: the texts the report quotes
        print(f"--- {r.slot_key} (p{r.page_start})\n{r.text}")
    assert len(got) == SECTIONS == len({r.slot_key for r in got})
    assert {(r.chunk_kind, r.state, r.vectors) for r in got} == {("list", "live", 1)}
    assert {r.page_start for r in got} == {2, 3} and all(r.first_document_id for r in got)
    prose = await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND "
                    "chunk_kind = 'prose' AND state = 'live'", s=w.source)  # fmt: skip
    assert prose[0][0] > 0  # the prose stays beside them


async def test_the_same_bytes_again_make_no_model_call_and_identical_section_chunks(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = captured(monkeypatch)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    before, calls = await sections(w), len(w.gw.extract)
    assert (await w.ingest()).outcome == "noop" and len(w.gw.extract) == calls
    first, again = seen
    lists = [[(c.chunk_hash, c.slot_key, c.text) for c in r.chunks if c.chunk_kind == "list"]
             for r in (first, again)]  # fmt: skip
    assert len(lists[0]) == SECTIONS and lists[1] == lists[0]
    assert await sections(w) == before


async def test_after_confirmation_the_reader_rows_cite_section_chunks_and_no_chunk_changes(
    engines: Any, settings: Settings
) -> None:
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    before = [(r.slot_key, r.chunk_hash, r.text) for r in await sections(w)]
    async with plain_session(engines[DbRole.SERVICE]) as s:
        codes = list((await s.execute(text(
            "SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 2"))).scalars())  # fmt: skip
        who, allowed = settings.legend_confirmers[0], settings.legend_confirmers
        for entry, code in zip(await lob_entries(w), codes, strict=True):
            assert await legend.touch_confirm_lob_entry(s, entry.entry_id, code, who, allowed) == (
                "confirmed"
            )
    calls = len(w.gw.extract)
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), w.source, "re_enrich")
    assert (await run_ingest(w.deps, started.run_id)).outcome == "ok"
    assert len(w.gw.extract) == calls  # stored replies only
    cited = await q(
        engines,
        "SELECT c.slot_key, c.chunk_kind, a.page_start = c.page_start AS same_page "
        "FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
        "WHERE c.source_id = :s AND c.state = 'live'",
        s=w.source,
    )
    assert len(cited) == 12  # one code per printed line: every verified row
    assert all(r.slot_key.startswith("Reader section > ") and r.chunk_kind == "list" for r in cited)
    assert all(r.same_page for r in cited)
    assert [(r.slot_key, r.chunk_hash, r.text) for r in await sections(w)] == before
    live = await q(engines, "SELECT slot_key, chunk_hash FROM chunk_ledger WHERE source_id = :s "
                   "AND state = 'live' ORDER BY 1, 2", s=w.source)  # fmt: skip
    assert len({r.slot_key for r in live}) == len(live)  # one live chunk per slot


async def test_a_pattern_document_gets_no_section_chunk_with_the_reader_on(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = captured(monkeypatch)
    off, on = (
        await world(engines, settings, PATTERN, False),
        await world(engines, settings, PATTERN),
    )
    assert (await off.ingest()).outcome == "ok" and (await on.ingest()).outcome == "ok"
    a, b = seen
    assert b.chunks == a.chunks and not any(c.chunk_kind == "list" for c in b.chunks)
    assert await sections(on) == [] and await on.rows() == await off.rows()


async def test_a_re_enrich_whose_reading_lacks_the_ledgers_section_chunks_is_refused(
    engines: Any, settings: Settings
) -> None:
    """The reader switched off after its sections went live: re-enrich cannot retire them, so it is
    refused (`re_enrich_content_differs`) and changes nothing; a re-baseline is the way (ADR 0053)."""
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    before = await sections(w)
    w.deps.settings = settings.model_copy(update={"reader_ingest_enabled": False})
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), w.source, "re_enrich")
    result = await run_ingest(w.deps, started.run_id)
    assert (result.outcome, result.halt_reason) == ("error", "re_enrich_content_differs")
    assert await sections(w) == before


async def test_a_document_read_before_section_chunks_gets_them_by_a_re_baseline_with_no_model_call(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run's reader version names how sections are built as well as the replies' key, so a
    document P2 read (no section chunk) may be re-baselined on the same bytes: its stored replies are
    reused and its section chunks go live (ADR 0053). The P2 run is simulated by the version and an
    empty section step."""
    with monkeypatch.context() as m:
        m.setattr(reader_ingest, "SECTIONS_VERSION", "s0")
        m.setattr(reader_ingest, "verified_sections", lambda *a: [])  # B6: the run's section step
        w = await world(engines, settings)
        assert (await w.ingest()).outcome == "ok"
    assert await sections(w) == []
    calls = len(w.gw.extract)
    started = await start_rebaseline(engines[DbRole.SERVICE], Enqueued(), w.source)
    assert (await run_ingest(w.deps, started.run_id)).outcome == "ok"
    assert len(w.gw.extract) == calls and len(await sections(w)) == SECTIONS
    version, _ = await w.last_ok()
    assert version.endswith(f"+{reader_ingest.SECTIONS_VERSION}")
