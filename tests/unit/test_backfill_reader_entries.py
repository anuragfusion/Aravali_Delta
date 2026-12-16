"""The entries backfill (ADR 0050 addendum): queue entries from STORED replies, entries only.

It never asks a model, never writes a chunk, a row, a run or a stored reply, writes only with --write,
and gives the same entries a production run would queue (it calls the same `llm_read_silent`).
Synthetic wordings only. Each guard has a test named for it.
"""

import inspect
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

import ops.backfill_reader_entries as mod
from core.config.settings import Settings
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.read_document import version_for
from core.enrichment.reader_ingest import llm_read_silent
from core.reader_run import read_config, read_config_for
from ops.backfill_reader_entries import (
    ModelCallRefused,
    NoModel,
    entries_from_stored,
    missing_pages,
    new_entries,
    parse,
)
from tests.unit.test_reader_ingest import DRAFT, Fake, Renders, cfg, chunk, doc, given


async def _stored(pages: int = 1) -> Any:
    chunks = [chunk(n) for n in range(1, pages + 1)]
    first = await llm_read_silent(Fake(), doc(pages), chunks, cfg(), given())  # type: ignore[arg-type]
    return first, chunks


async def test_a_missing_reply_half_skips_the_source_and_never_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("read a page for a source with a missing half")

    monkeypatch.setattr(mod, "llm_read_silent", boom)
    first, chunks = await _stored(2)
    partial = {k: v for k, v in first.new_halves.items() if k != (2, "sections")}
    out = await entries_from_stored(doc(2), chunks, cfg(), partial, Renders(), True)
    assert isinstance(out, str) and "2" in out and "missing" in out
    assert missing_pages(doc(2), partial) == [2]


async def test_with_every_half_stored_it_queues_what_a_production_run_queues() -> None:
    first, chunks = await _stored()
    got = await entries_from_stored(doc(), chunks, cfg(), first.new_halves, Renders(), True)
    assert got == first.legend and got  # the same entries, from the same function


async def test_the_backfill_model_refuses_any_call() -> None:
    first, chunks = await _stored(2)
    partial = {k: v for k, v in first.new_halves.items() if k != (2, "legend")}
    with pytest.raises(ModelCallRefused):  # defence in depth: even past the skip, no model answers
        await llm_read_silent(NoModel(), doc(2), chunks, cfg(), given(partial))  # type: ignore[arg-type]


async def test_a_closed_gate_queues_nothing() -> None:
    first, chunks = await _stored()
    off = await entries_from_stored(doc(), chunks, cfg(), first.new_halves, Renders(), False)
    assert off == "gate closed"
    with_rows = [replace(chunks[0], appetite=(DRAFT,))]
    closed = await entries_from_stored(doc(), with_rows, cfg(), first.new_halves, Renders(), True)
    assert closed == "gate closed"


def _cand(wording: str, page: int = 1, kind: str = "heading") -> LegendCandidate:
    return LegendCandidate(page, kind, None, False, wording, wording)


def test_entries_already_present_are_not_new_and_a_repeat_inserts_nothing() -> None:
    found = (_cand("word-a"), _cand("word-b", kind="legend"))
    present = [(1, "heading", None, "word-a")]
    assert new_entries(found, present) == (found[1],)
    assert new_entries(found, [(1, "heading", None, "word-a"), (1, "legend", None, "word-b")]) == ()


async def test_dry_run_writes_nothing_and_write_inserts_only_the_new_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[Any, ...]] = []

    async def insert(session: Any, document_id: Any, entries: Any) -> int:
        calls.append(tuple(entries))
        return len(entries)

    async def fetch(session: Any, document_id: Any) -> list[Any]:
        return [SimpleNamespace(page=1, kind="heading", mark=None, wording="word-a")]

    monkeypatch.setattr(mod.legend, "insert_legend_entries", insert)
    monkeypatch.setattr(mod.legend, "fetch_legend_entries", fetch)
    found = (_cand("word-a"), _cand("word-b"))
    assert await mod.apply_entries(object(), "doc-1", found, write=False) == (1, 1)
    assert calls == []  # a dry run reaches no insert
    assert await mod.apply_entries(object(), "doc-1", found, write=True) == (1, 1)
    assert calls == [(found[1],)]  # only what was not already queued


def test_nothing_but_legend_entries_is_ever_written() -> None:
    src = inspect.getsource(mod)
    for banned in ("insert_reader_replies", "ledger.", "insert_run", "UPDATE", "DELETE", "touch_"):
        assert banned not in src, banned


def test_pending_is_the_default_and_dry_run_is_the_default() -> None:
    a = parse([])
    assert a.pending and not a.write and not a.sources
    assert parse(["--write"]).write


def test_naming_sources_and_pending_together_is_refused() -> None:
    with pytest.raises(SystemExit):
        parse(["--pending", "00000000-0000-7000-8000-000000000001"])


def test_the_script_reads_the_same_version_as_production(settings: Settings) -> None:
    deps = SimpleNamespace(settings=settings)
    inputs = SimpleNamespace(
        run=SimpleNamespace(tenant_id="GLOBAL", trace_id="t-1"), carrier_name="carrier-A"
    )
    a = read_config(deps, inputs)  # type: ignore[arg-type]
    b = read_config_for(settings, "GLOBAL", "t-1", "carrier-A")
    assert (
        version_for(a) == version_for(b) and a == b
    )  # a stored reply is found only under this key


def test_no_carrier_specific_branch_in_the_script() -> None:
    src = inspect.getsource(mod)
    assert "carrier ==" not in src and "carrier in (" not in src and "carrier_name ==" not in src
