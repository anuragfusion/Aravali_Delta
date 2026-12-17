"""The page reader in live ingest (ADR 0052), on a REAL silent document and its REAL recorded reply.

Arch wholesale: the pattern path drafts no row; the recorded reply verifies 12 rows on two printed
lines. The gateway is faked to replay that reply; no model is called. Codes are confirmed the way a
person does it (the definer function, a reviewer from Settings); the codes are TEST codes read from
the reference table, not a claim about what the document means. Skipped if the sample is absent.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

import core.ingest as ingest_mod
from core.chunking.pipeline import read_pdf
from core.chunking.sections_schema import SectionsReading, ask
from core.chunking.vision import reading_order_text
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.grid_rows import page_counts, run_counts
from core.hashing.hashes import raw_hash
from core.ingest import run_ingest
from core.ingest_trigger import start_re_enrich
from core.models.runs import Queue
from tests.factories import GLOBAL, make_carrier, make_source
from tests.g2c_release_helpers import Enqueued, q, x
from tests.ingest_helpers import CountingClassifier, MemStore, deps, salted, start_run

pytestmark = pytest.mark.integration
SAMPLES = Path("tests/fixtures/samples")
ARCH = SAMPLES / "arch-wholesale-appetite-guide.pdf"
REPLY = Path("tests/fixtures/reader_replies/arch-wholesale-appetite-guide.json")


@pytest.fixture(autouse=True)
def _samples() -> None:
    if not ARCH.exists():
        pytest.skip("sample guides not downloaded (ops/fetch_samples.py)")


class Replay(CountingClassifier):
    """Replays the recorded reply page by page; every extract call is counted."""

    def __init__(self, data: bytes) -> None:
        super().__init__()
        doc = read_pdf(data)
        self.page_of = {ask(reading_order_text(p)): p.number for p in doc.pages}
        self.pages = json.loads(REPLY.read_text())["pages"]
        self.extract: list[tuple[int, str]] = []

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        n, kind = self.page_of[data], "sections" if schema is SectionsReading else "legend"
        self.extract.append((n, kind))
        return schema.model_validate(self.pages[str(n)][kind]["reading"])


class World:
    def __init__(self, engines: Any, settings: Settings, source: UUID, data: bytes) -> None:
        self.engines, self.source, self.data = engines, source, data
        self.store, self.gw = MemStore(), Replay(data)
        self.deps = deps(engines, settings, Queue.GLOBAL, self.store, self.gw)

    async def ingest(self) -> Any:
        run = await start_run(self.engines, self.store, tenant=GLOBAL, queue=Queue.GLOBAL,
                              source=self.source, data=self.data)  # fmt: skip
        return await run_ingest(self.deps, run)

    async def rows(self) -> list[Any]:
        """Sorted in full: two rows may share every ORDER BY column (one class on two pages)."""
        return sorted(await self._rows(), key=lambda r: json.dumps(list(r), sort_keys=True))

    async def _rows(self) -> list[Any]:
        return await q(
            self.engines,
            "SELECT a.lob_code, a.class_label, a.appetite, a.jurisdiction_code, a.page_start, "
            "a.provenance FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
            "WHERE c.source_id = :s AND c.state = 'live' ORDER BY 1, 2, 3, 4",
            s=self.source,
        )

    async def last_ok(self) -> Any:
        return (await q(self.engines, "SELECT reader_version, reader_counts FROM ingestion_runs "
                        "WHERE source_id = :s AND outcome = 'ok' ORDER BY finished_at DESC LIMIT 1",
                        s=self.source))[0]  # fmt: skip


async def world(engines: Any, settings: Settings, pdf: Path = ARCH, on: bool = True) -> World:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL, "carrier_site", await make_carrier(s))
    on_off = settings.model_copy(update={"reader_ingest_enabled": on})
    return World(engines, on_off, source, pdf.read_bytes())


def captured(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every IngestRequest the worker hands to the apply transaction."""
    seen: list[Any] = []
    real = ingest_mod.ingest

    async def spy(s: Any, req: Any, settings: Any) -> Any:
        seen.append(req)
        return await real(s, req, settings)

    monkeypatch.setattr(ingest_mod, "ingest", spy)
    return seen


async def lob_entries(w: World) -> list[Any]:
    async with plain_session(w.engines[DbRole.SERVICE]) as s:
        (doc,) = (await q(w.engines, "SELECT document_id FROM documents WHERE source_id = :s "
                          "AND superseded_by IS NULL", s=w.source))[0]  # fmt: skip
        return [e for e in await legend.fetch_legend_entries(s, doc) if e.kind == "lob"]


async def test_before_any_confirmation_verified_rows_are_counted_and_the_lines_are_queued(
    engines: Any, settings: Settings
) -> None:
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    assert await w.rows() == []  # no confirmed code: no row
    version, counts = await w.last_ok()
    assert version is not None
    no_grid = run_counts([]) | {"grid_section_rows_dropped": 0, "grid_section_line_ignored": 0}
    no_grid |= page_counts({}, None)  # B7: grid_pages and each key refusal, all 0
    assert counts == {"pages_unread": 0, "rows_verified": 12, "rows_written": 0, "rows_no_code": 12,
                      "classes_verified_on_page": 0} | no_grid  # B6: Arch has no grid  # fmt: skip
    queued = await lob_entries(w)
    assert len(queued) == 2 and all(e.code is None and e.confirmed_by is None for e in queued)
    assert len(w.gw.extract) == 6  # 3 pages x 2 readers, each once
    raw = raw_hash(salted(w.data, w.source))
    ((n,),) = await q(engines, "SELECT count(*) FROM reader_replies WHERE raw_hash = :h", h=raw)
    assert n == 6


async def test_a_second_ingest_of_the_same_bytes_makes_no_model_call_and_derives_the_same(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = captured(monkeypatch)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    calls = len(w.gw.extract)
    assert (await w.ingest()).outcome == "noop"
    assert len(w.gw.extract) == calls  # every half was stored: zero model calls
    first, again = seen
    # the classifier skips a chunk the ledger already holds, so compare what the reader decides
    assert [(c.chunk_hash, c.slot_key, c.appetite) for c in again.chunks] == [
        (c.chunk_hash, c.slot_key, c.appetite) for c in first.chunks
    ]
    assert again.legend_entries == first.legend_entries
    assert (again.reader_version, again.reader_counts) == (
        first.reader_version,
        first.reader_counts,
    )


async def test_after_confirmation_a_re_enrich_writes_one_row_per_code_with_no_model_call(
    engines: Any, settings: Settings
) -> None:
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    one_line, two_lines = sorted(await lob_entries(w), key=lambda e: e.wording)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        # TEST codes: any three from the reference table; they say nothing about the document
        codes = list((await s.execute(text(
            "SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 3"))).scalars())  # fmt: skip
        who, allowed = settings.legend_confirmers[0], settings.legend_confirmers
        assert (
            await legend.touch_confirm_lob_entry(s, one_line.entry_id, codes[0], who, allowed)
            == "confirmed"
        )
        assert (
            await legend.touch_confirm_lob_codes(s, two_lines.entry_id, codes[1:], who, allowed)
            == "confirmed"
        )
    calls = len(w.gw.extract)
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), w.source, "re_enrich")
    assert (await run_ingest(w.deps, started.run_id)).outcome == "ok"
    assert len(w.gw.extract) == calls  # stored replies only
    rows = await w.rows()
    by_line = Counter((r.provenance["lob_text"], r.lob_code) for r in rows)
    per_line = Counter(r.provenance["lob_text"] for r in rows)
    assert {lob for (line, lob) in by_line if line == one_line.wording} == {codes[0]}
    assert {lob for (line, lob) in by_line if line == two_lines.wording} == set(codes[1:])
    assert by_line[(two_lines.wording, codes[1])] == by_line[(two_lines.wording, codes[2])]
    assert per_line[one_line.wording] + per_line[two_lines.wording] // 2 == 12  # every verified row
    assert all(r.provenance["extractor"] == "reader" and r.appetite == "unknown" for r in rows)
    _, counts = await w.last_ok()
    assert (counts["rows_written"], counts["rows_no_code"]) == (len(rows), 0)
    again = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), w.source, "re_enrich")
    result = await run_ingest(w.deps, again.run_id)  # the same bytes, read again: nothing changes
    assert (result.outcome, result.inserted, result.retired) == ("ok", 0, 0)
    assert len(w.gw.extract) == calls and await w.rows() == rows


async def test_replies_are_stored_even_when_the_run_halts(engines: Any, settings: Settings) -> None:
    w = await world(engines, settings)
    await x(
        engines, "UPDATE sources_registry SET status = 'halted' WHERE source_id = :s", s=w.source
    )
    assert (await w.ingest()).outcome == "halted"
    raw = raw_hash(salted(w.data, w.source))
    ((n,),) = await q(engines, "SELECT count(*) FROM reader_replies WHERE raw_hash = :h", h=raw)
    assert n == 6 and await w.rows() == []


async def test_with_the_reader_off_a_global_document_gets_no_rows_and_the_same_chunks_as_with_it_on(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replaces the pattern-path parity test (ADR 0056, owner-approved 2026-12-17): with no pattern path,
    the flag decides whether a document gets a reader at all. Off: no model call, no row, no reader
    version or counts. On: the reader only ADDS its section chunks; every other chunk is unchanged."""
    seen = captured(monkeypatch)
    off, on = await world(engines, settings, on=False), await world(engines, settings)
    assert (await off.ingest()).outcome == "ok" and (await on.ingest()).outcome == "ok"
    a, b = seen
    assert off.gw.extract == [] and on.gw.extract != []
    assert a.row_count == 0 and await off.rows() == []
    assert (a.reader_version, a.reader_counts) == (None, None) == (await off.last_ok())
    assert b.reader_version is not None
    added = [c for c in b.chunks if c.slot_key.startswith("Reader section")]
    assert added and [c for c in b.chunks if c not in added] == list(a.chunks)
