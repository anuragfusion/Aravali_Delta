"""The switch column (ADR 0057), and moving a source that still holds pattern rows to reader rows.

The pattern path is gone (ADR 0056), so the switch no longer changes what a run reads; its column and
checks stay until a migration removes them. What still matters is the deploy: 37 sources hold rows the
pattern path wrote, and their next runs read with the reader. Here those old rows are SYNTHETIC
("fictitious class N", a test code) on the Arch guide, put there by a stand-in reader on the first
ingest only; they are not a claim about the document. REAL recorded replies, replayed: no model call.
"""

import json
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.db.repositories.reader_replies import insert_reader_replies
from core.db.repositories.sources import fetch_source, touch_source_reader_switch
from core.enrichment.read_document import version_for
from core.hashing.hashes import raw_hash
from core.ingest import run_ingest
from core.ingest_trigger import start_re_enrich, start_rebaseline
from core.models.appetite import AppetiteDraft
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.reader_run import read_config_for
from ops.backfill_reader_entries import backfill_source
from tests.factories import make_carrier, make_source, make_tenant
from tests.g2c_release_helpers import Enqueued, q, x
from tests.ingest_helpers import CountingClassifier, reader_drafts, salted
from tests.integration.test_reader_ingest import ARCH, REPLY, World, lob_entries, world

pytestmark = pytest.mark.integration
WHO = "test-reviewer"


@pytest.fixture(autouse=True)
def _samples() -> None:
    if not ARCH.exists():
        pytest.skip("sample guides not downloaded (ops/fetch_samples.py)")


class EmptyReader(CountingClassifier):
    """Every page reads as empty: no section, no legend. Counts the calls; invents nothing."""

    def __init__(self) -> None:
        super().__init__()
        self.extract = 0

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        self.extract += 1
        empty = {"sections": [], "uncertain": []} if "sections" in schema.model_fields else {}
        return schema.model_validate(empty or {"legend": []})


async def switch(w: World, who: str | None = WHO) -> None:
    async with plain_session(w.engines[DbRole.GLOBAL]) as s:
        assert await touch_source_reader_switch(s, w.source, who)


def old_pattern_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three synthetic rows on the first three prose chunks, as rows the pattern path left live."""
    seen: dict[str, int] = {}

    def draft_for(c: Any) -> AppetiteDraft | None:
        i = seen.setdefault(c.chunk_hash, len(seen)) if c.chunk_kind == "prose" else 3
        return AppetiteDraft("BOP", f"fictitious class {i}", "target", "Target", 0.9, f"x{i}", 1) \
            if i < 3 else None  # fmt: skip

    reader_drafts(monkeypatch, draft_for)


async def run(w: World, mode: str) -> Any:
    svc = w.engines[DbRole.SERVICE]
    if mode == "rebaseline":
        started = await start_rebaseline(svc, Enqueued(), w.source)
    else:
        started = await start_re_enrich(svc, Enqueued(), w.source, mode)
    return await run_ingest(w.deps, started.run_id)


def by_extractor(rows: list[Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        key = r.provenance.get("extractor") or "pattern"
        out[key] = out.get(key, 0) + 1
    return out


# ---- the switch itself -------------------------------------------------------------------------


async def test_a_switch_without_a_named_person_is_refused_by_the_check(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, "GLOBAL", "carrier_site", await make_carrier(s))
    for by in (None, "  "):
        with pytest.raises(IntegrityError):
            await x(engines, "UPDATE sources_registry SET reader_switched_at = now(), "
                    "reader_switched_by = :b WHERE source_id = :s", s=source, b=by)  # fmt: skip
    with pytest.raises(IntegrityError):
        await x(engines, "UPDATE sources_registry SET reader_switched_by = 'p' "
                "WHERE source_id = :s", s=source)  # fmt: skip


async def test_a_switch_and_its_undo_are_read_back_by_fetch_source(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, "GLOBAL", "carrier_site", await make_carrier(s))
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert not (await fetch_source(s, source)).reader_switched  # type: ignore[union-attr]
        assert await touch_source_reader_switch(s, source, WHO)
        assert (await fetch_source(s, source)).reader_switched  # type: ignore[union-attr]
    ((by,),) = await q(engines, "SELECT reader_switched_by FROM sources_registry "
                       "WHERE source_id = :s", s=source)  # fmt: skip
    assert by == WHO
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await touch_source_reader_switch(s, source, None)
        assert not (await fetch_source(s, source)).reader_switched  # type: ignore[union-attr]
    assert await q(engines, "SELECT 1 FROM sources_registry WHERE source_id = :s "
                   "AND (reader_switched_at IS NOT NULL OR reader_switched_by IS NOT NULL)",
                   s=source) == []  # fmt: skip


async def test_only_a_global_source_can_be_switched(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_source(s, await make_tenant(s), "upload", None)
        assert not await touch_source_reader_switch(s, tenant, WHO)
    assert await q(engines, "SELECT 1 FROM sources_registry WHERE source_id = :s "
                   "AND reader_switched_at IS NOT NULL", s=tenant) == []  # fmt: skip


# ---- a source that still holds pattern rows ----------------------------------------------------------


async def test_a_source_whose_reader_reads_no_rows_halts_and_keeps_every_old_row(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deploy's safety net: a source that held rows and now reads none halts and keeps them all."""
    old_pattern_rows(monkeypatch)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    before = await w.rows()
    assert len(before) == 3
    monkeypatch.undo()  # the real reader from here on, reading every page as empty
    w.gw = EmptyReader()
    w.deps.gateway = w.gw
    result = await run(w, "rebaseline")
    assert w.gw.extract > 0
    assert result.outcome == "halted" and "rows_vanished" in (result.halt_reason or "")
    assert await w.rows() == before


async def test_two_runs_move_a_source_from_old_pattern_rows_to_reader_rows(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_pattern_rows(monkeypatch)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    assert by_extractor(await w.rows()) == {"pattern": 3} and w.gw.extract == []
    monkeypatch.undo()  # the real reader from here on
    await store_recorded_replies(w)  # the paid read, done before the run (ADR 0057 order)
    out = await backfill_source(engines[DbRole.GLOBAL], w.store, w.deps.settings, w.source,
                                write=True)  # fmt: skip
    assert not isinstance(out, str), out  # read from its stored replies
    await confirm_lines(w, settings)
    calls = len(w.gw.extract)
    assert (await run(w, "rebaseline")).outcome == "ok"
    both = by_extractor(await w.rows())
    assert both["pattern"] == 3 and both["reader"] > 0 and len(both) == 2  # both live until run two
    assert (await run(w, "re_enrich")).outcome == "ok"
    assert by_extractor(await w.rows()) == {"reader": both["reader"]}
    assert len(w.gw.extract) == calls  # both runs from stored replies: no model call


async def store_recorded_replies(w: World) -> None:
    """The recorded reply, stored for these bytes under the live reader version."""
    cfg = read_config_for(w.deps.settings, GLOBAL, uuid7())
    pages = json.loads(REPLY.read_text())["pages"]
    halves = {(int(n), kind): half for n, page in pages.items() for kind, half in page.items()}
    async with plain_session(w.engines[DbRole.GLOBAL]) as s:
        raw = raw_hash(salted(w.data, w.source))
        assert await insert_reader_replies(s, raw, version_for(cfg), halves) == len(halves)


async def confirm_lines(w: World, settings: Settings) -> None:
    """TEST codes from the reference table, confirmed the way a person does it (test_reader_ingest)."""
    one_line, two_lines = sorted(await lob_entries(w), key=lambda e: e.wording)
    async with plain_session(w.engines[DbRole.SERVICE]) as s:
        codes = list((await s.execute(text(
            "SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 3"))).scalars())  # fmt: skip
        who, allowed = settings.legend_confirmers[0], settings.legend_confirmers
        assert await legend.touch_confirm_lob_entry(s, one_line.entry_id, codes[0], who, allowed) \
            == "confirmed"  # fmt: skip
        assert await legend.touch_confirm_lob_codes(s, two_lines.entry_id, codes[1:], who, allowed) \
            == "confirmed"  # fmt: skip
