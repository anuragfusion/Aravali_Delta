"""The rows guard on the re-enrich path (ADR 0048): a re-enrich that turns a source with appetite rows
into one with none HALTS and stores nothing, and a release does not lift it (it lifts the 30% fraction
only, invariant 3). Rows sit on the first 5 table rows only, so the fraction (5 of 44) never trips and
only this guard can. Synthetic tables only ("Row 7"); the drafts are obviously fictitious."""

import re
from dataclasses import replace
from typing import Any

import pytest

import core.ingest as ingest_mod
import core.re_enrich as re_enrich_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.ops import fetch_ops_rows
from core.models.appetite import AppetiteDraft
from core.models.ingest import IncomingChunk
from tests.g2c_release_helpers import one, read_pdf_from
from tests.integration.test_re_enrich import _approve, changing, ledger, re_enrich
from tests.integration.test_rebaseline_job import ingested

pytestmark = pytest.mark.integration
ROW = re.compile(r"\bRow (\d+)\b")
RUN_ROWS = 5


def rows_on(monkeypatch: pytest.MonkeyPatch, keep: int) -> None:
    """Rows on the first RUN_ROWS table rows; of those only the first `keep` keep theirs."""

    def attach(chunks: list[IncomingChunk], carrier: str | None) -> tuple[Any, tuple[str, ...]]:
        out = []
        for c in chunks:
            m = ROW.search(c.text)
            n = int(m.group(1)) if c.chunk_kind == "table_row" and m else None
            has = n is not None and n < keep
            draft = AppetiteDraft("BOP", f"class {n}", "target", "Target", 0.9, f"rule {n}", 1)
            out.append(replace(c, appetite=(draft,) if has else ()))
        return out, ()

    monkeypatch.setattr(ingest_mod, "attach_appetite", attach)
    monkeypatch.setattr(re_enrich_mod, "attach_appetite", attach)


async def live_rows(engines: Any, source: Any) -> int:
    (n,) = await one(
        engines,
        "SELECT count(*) FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
        " WHERE c.source_id = :s AND c.state = 'live'",
        s=source,
    )
    return int(n)


async def test_a_re_enrich_that_reads_no_rows_from_a_source_with_rows_halts_and_stores_nothing(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows_on(monkeypatch, RUN_ROWS)
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    assert await live_rows(engines, source) == RUN_ROWS
    before = await ledger(engines, source)
    changing(monkeypatch, RUN_ROWS)  # the same 5 chunks change: 5 of 44 is under the 30% fraction
    rows_on(monkeypatch, 0)
    run, result = await re_enrich(engines, d, source)
    assert (result.outcome, "rows_vanished" in (result.halt_reason or "")) == ("halted", True)
    assert await ledger(engines, source) == before and await live_rows(engines, source) == RUN_ROWS
    (status,) = await one(
        engines, "SELECT status FROM sources_registry WHERE source_id = :s", s=source
    )
    assert status == "halted" and run is not None


async def test_a_release_does_not_lift_the_rows_guard_on_re_enrich(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.ingest import run_ingest

    rows_on(monkeypatch, RUN_ROWS)
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, RUN_ROWS)
    rows_on(monkeypatch, 0)
    run, _ = await re_enrich(engines, d, source)
    released = await run_ingest(d, await _approve(engines, run))
    assert released.outcome == "halted" and "rows_vanished" in (released.halt_reason or "")
    assert await live_rows(engines, source) == RUN_ROWS


async def test_a_re_enrich_that_keeps_some_rows_goes_through(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows_on(monkeypatch, RUN_ROWS)
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, RUN_ROWS)
    rows_on(monkeypatch, 3)  # 5 -> 3 is under neither the vanish halt nor, here, a stop
    _, result = await re_enrich(engines, d, source)
    assert result.outcome == "ok"
    assert await live_rows(engines, source) == 3


async def test_a_re_enrich_of_a_source_that_never_had_rows_is_not_halted_for_having_none(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows_on(monkeypatch, 0)
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, RUN_ROWS)
    _, result = await re_enrich(engines, d, source)
    assert result.outcome == "ok"


async def health(engines: Any, source: Any) -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        found = await fetch_ops_rows(s, None, 100000, 0, 0.5)
    return next(r["health"] for r in found if str(r["source_id"]) == str(source))


async def test_a_re_enrich_that_drops_rows_under_the_ratio_is_flagged_rows_dropped(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same bytes, so the carrier changed nothing: rows falling is always our code (owner 2026-12-09)."""
    rows_on(monkeypatch, RUN_ROWS)
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, RUN_ROWS)
    rows_on(monkeypatch, 2)  # 5 -> 2 is under 0.5 of 5
    _, result = await re_enrich(engines, d, source)
    assert result.outcome == "ok" and await live_rows(engines, source) == 2
    assert await health(engines, source) == "rows_dropped"


async def test_a_re_enrich_that_keeps_rows_over_the_ratio_is_not_flagged(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows_on(monkeypatch, RUN_ROWS)
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, RUN_ROWS)
    rows_on(monkeypatch, 3)
    await re_enrich(engines, d, source)
    assert await health(engines, source) != "rows_dropped"
