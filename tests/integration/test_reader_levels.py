"""Reader rows take their level from THIS document's confirmed legend and heading entries (ADR 0054),
on the REAL Arch wholesale guide and its REAL recorded reply (replayed: no model is called).

Every code and level below is a TEST value, confirmed the way a person does it (the definer function,
a reviewer from Settings). None is a claim about what the document means."""

import importlib
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.confirmed_levels import CONFIRMED_ENTRY
from core.ingest import run_ingest
from core.ingest_trigger import start_re_enrich
from tests.g2c_release_helpers import Enqueued, q
from tests.integration.test_reader_ingest import ARCH, World, world

pytestmark = pytest.mark.integration
TEST_LEVEL = "acceptable"  # a TEST value: not what any heading of the document means


@pytest.fixture(autouse=True)
def _samples() -> None:
    if not ARCH.exists():
        pytest.skip("sample guides not downloaded (ops/fetch_samples.py)")


async def latest_entries(w: World) -> list[Any]:
    async with plain_session(w.engines[DbRole.SERVICE]) as s:
        (doc,) = (await q(w.engines, "SELECT document_id FROM documents WHERE source_id = :s "
                          "AND superseded_by IS NULL", s=w.source))[0]  # fmt: skip
        return await legend.fetch_legend_entries(s, doc)


async def confirm(w: World, settings: Settings, kind: str, values: list[str]) -> list[Any]:
    """Confirms every unconfirmed entry of `kind`, the i-th with values[i % len]. Returns them."""
    who, allowed = settings.legend_confirmers[0], settings.legend_confirmers
    done = [e for e in await latest_entries(w) if e.kind == kind and e.confirmed_by is None]
    async with plain_session(w.engines[DbRole.SERVICE]) as s:
        for i, e in enumerate(done):
            v = values[i % len(values)]
            fn = (
                legend.touch_confirm_lob_entry
                if kind == "lob"
                else legend.touch_confirm_legend_entry
            )
            assert await fn(s, e.entry_id, v, who, allowed) == "confirmed"
    return done


async def codes_for(w: World) -> list[str]:
    async with plain_session(w.engines[DbRole.SERVICE]) as s:
        sql = "SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 2"
        return list((await s.execute(text(sql))).scalars())


async def re_enrich(w: World) -> None:
    started = await start_re_enrich(w.engines[DbRole.SERVICE], Enqueued(), w.source, "re_enrich")
    assert (await run_ingest(w.deps, started.run_id)).outcome == "ok"


async def chunks(w: World) -> list[Any]:
    """Slot, hash and text. Not the id: a row change supersedes the section chunk with the SAME hash
    (ADR 0053, invariant 5), exactly as a code confirmation already does."""
    return await q(w.engines, "SELECT slot_key, chunk_hash, text FROM chunk_ledger "
                   "WHERE source_id = :s AND state = 'live' ORDER BY slot_key", s=w.source)  # fmt: skip


async def coded_world(engines: Any, settings: Settings) -> World:
    """Ingested, both printed lines confirmed with TEST codes, re-enriched: 12 rows, level unknown."""
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    await confirm(w, settings, "lob", await codes_for(w))
    await re_enrich(w)
    rows = await w.rows()
    assert len(rows) == 12 and {r.appetite for r in rows} == {"unknown"}
    return w


async def test_after_a_level_confirmation_re_enrich_changes_rows_not_chunks_with_no_model_call(
    engines: Any, settings: Settings
) -> None:
    w = await coded_world(engines, settings)
    before, calls = await chunks(w), len(w.gw.extract)
    headings = await confirm(w, settings, "heading", [TEST_LEVEL])
    assert headings  # the reader's verified headings were queued as entries
    await re_enrich(w)
    assert len(w.gw.extract) == calls  # stored replies only
    assert await chunks(w) == before  # same slots, hashes, texts
    rows = await w.rows()
    assert len(rows) == 12 and {r.appetite for r in rows} == {TEST_LEVEL}
    ids = {f"{CONFIRMED_ENTRY}:{e.entry_id}" for e in headings}
    assert all(r.provenance["level_source"] == "heading" for r in rows)
    assert all(r.provenance["level_evidence"] in ids for r in rows)
    assert all(r.provenance["review_reason"] is None for r in rows)


async def test_a_reader_level_comes_only_from_this_documents_confirmed_entry(
    engines: Any, settings: Settings
) -> None:
    """Another source's copy of the same guide has its headings confirmed: this one stays unknown
    (no pre-fill, ADR 0050). Then this document's own confirmation gives the level."""
    w = await coded_world(engines, settings)
    other = await world(engines, settings)
    assert (await other.ingest()).outcome == "ok"
    assert await confirm(other, settings, "heading", ["target"])  # a TEST value
    await re_enrich(w)
    assert {r.appetite for r in await w.rows()} == {"unknown"}
    assert all(r.provenance.get("level_evidence") is None for r in await w.rows())
    await confirm(w, settings, "heading", [TEST_LEVEL])
    await re_enrich(w)
    assert {r.appetite for r in await w.rows()} == {TEST_LEVEL}


# Every carrier-keyed level source the pattern path read, deleted in ADR 0056 layer B.
CARRIER_MODULES = ("core.enrichment.wording", "core.enrichment.level_words")
CARRIER_CSV = Path(__file__).resolve().parents[2] / "seeds" / "level_words.csv"


def _gone(module: str) -> bool:
    try:
        importlib.import_module(module)
    except ModuleNotFoundError:
        return True
    return False


async def test_the_reader_path_reaches_no_carrier_level_table_and_levels_come_only_from_confirmed_entries(
    engines: Any, settings: Settings
) -> None:
    """Replaces the level-words test (ADR 0056, owner-approved 2026-12-17): the carrier tables and the
    level-words CSV no longer exist, so no path can reach them, and reader rows still get their level,
    from this document's confirmed entry."""
    assert all(_gone(m) for m in CARRIER_MODULES) and not CARRIER_CSV.exists()
    w = await coded_world(engines, settings)
    headings = await confirm(w, settings, "heading", [TEST_LEVEL])
    await re_enrich(w)
    rows = await w.rows()
    assert rows and {r.appetite for r in rows} == {TEST_LEVEL}
    ids = {f"{CONFIRMED_ENTRY}:{e.entry_id}" for e in headings}
    assert all(r.provenance["level_evidence"] in ids for r in rows)
