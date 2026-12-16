"""Switching a named source from the pattern path to the page reader (ADR 0057), in two runs.

A person sets the switch; the next re-baseline reads the document with the reader (its section chunks
and rows go live beside the pattern rows), and a re-enrich then supersedes the pattern rows away with
the tested re-enrich path. Real guides and their REAL recorded replies, replayed: no model is called.
The pattern rows on the Arch guide are SYNTHETIC ("fictitious class N", a test code): Arch's pattern
path drafts nothing, so the test gives it drafts to retire. They are not a claim about the document.
"""

import json
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.db.repositories.reader_replies import insert_reader_replies
from core.db.repositories.sources import fetch_source, touch_source_reader_switch
from core.enrichment import appetite_rows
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
from tests.ingest_helpers import CountingClassifier, salted
from tests.integration.test_reader_ingest import ARCH, PATTERN, REPLY, World, lob_entries, world

pytestmark = pytest.mark.integration
WHO = "test-reviewer"


@pytest.fixture(autouse=True)
def _samples() -> None:
    if not (ARCH.exists() and PATTERN.exists()):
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


def synthetic_drafts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three synthetic pattern rows on the first three chunks: something for the switch to retire."""

    def fake(chunks: list[Any], carrier: str | None) -> tuple[list[Any], tuple[str, ...]]:
        out = list(chunks)
        for i in range(3):
            d = AppetiteDraft("BOP", f"fictitious class {i}", "target", "Target", 0.9, f"x{i}", 1)
            out[i] = replace(out[i], appetite=(d,))
        return out, ()

    monkeypatch.setattr(appetite_rows, "attach_appetite", fake)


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


# ---- what the switch changes in a run ----------------------------------------------------------


async def test_a_switched_pattern_document_is_read_and_one_not_switched_is_not(
    engines: Any, settings: Settings
) -> None:
    kept, moved = await world(engines, settings, PATTERN), await world(engines, settings, PATTERN)
    for w in (kept, moved):
        w.gw = EmptyReader()
        w.deps.gateway = w.gw
    await switch(moved)
    assert (await kept.ingest()).outcome == "ok" and (await moved.ingest()).outcome == "ok"
    assert kept.gw.extract == 0 and moved.gw.extract > 0  # type: ignore[attr-defined]
    assert by_extractor(await kept.rows()).get("pattern", 0) > 0
    assert await moved.rows() == []  # an empty reading writes nothing; no pattern row either


async def test_a_switch_whose_reader_reads_no_rows_halts_and_keeps_every_pattern_row(
    engines: Any, settings: Settings
) -> None:
    w = await world(engines, settings, PATTERN)
    w.gw = EmptyReader()
    w.deps.gateway = w.gw
    assert (await w.ingest()).outcome == "ok"
    before = await w.rows()
    assert before and w.gw.extract == 0
    await switch(w)
    result = await run(w, "rebaseline")
    assert result.outcome == "halted" and "rows_vanished" in (result.halt_reason or "")
    assert await w.rows() == before


async def test_two_runs_move_a_switched_source_from_pattern_rows_to_reader_rows(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    synthetic_drafts(monkeypatch)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    assert by_extractor(await w.rows()) == {"pattern": 3} and w.gw.extract == []  # gate closed
    await store_recorded_replies(w)  # the paid read, done before the switch (ADR 0057 order)
    await switch(w)
    out = await backfill_source(engines[DbRole.GLOBAL], w.store, w.deps.settings, w.source,
                                write=True)  # fmt: skip
    assert not isinstance(out, str), out  # the switched source is read from its stored replies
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
    cfg = read_config_for(w.deps.settings, GLOBAL, uuid7(), None)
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


async def test_undo_before_any_run_leaves_the_pattern_path_exactly_as_it_was(
    engines: Any, settings: Settings
) -> None:
    w = await world(engines, settings, PATTERN)
    w.gw = EmptyReader()
    w.deps.gateway = w.gw
    await switch(w)
    await switch(w, None)  # the preview failed the per-document gate: undone before any run
    assert (await w.ingest()).outcome == "ok"
    assert w.gw.extract == 0 and by_extractor(await w.rows()).get("pattern", 0) > 0
