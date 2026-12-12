"""Re-enrich and enrich-retry through the worker path (ADR 0044). The same stored bytes, the same parser,
new enrichment: a changed chunk is superseded by a new revision in one transaction, its vector carried,
nothing embedded; an unchanged one is only marked current. Synthetic tables only ("Row 7")."""

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

import core.enrichment.run as run_mod
import core.enrichment.version as ev
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import release as release_repo
from core.ingest import run_ingest
from core.ingest_trigger import start_re_enrich
from core.models.ingest import IngestResult
from core.models.runs import TriggerError
from tests.g2c_release_helpers import Enqueued, one, q, read_pdf_from, x
from tests.integration.test_rebaseline_job import ingested

pytestmark = pytest.mark.integration
ROW = re.compile(r"\bRow (\d+)\b")
NEXT = "e-test-next"


def changing(monkeypatch: pytest.MonkeyPatch, rows: int, *, fail: bool = False) -> None:
    """Enrichment that now reads the first `rows` table rows differently (or fails on them)."""
    orig = run_mod.enrich

    def enrich(c: Any, ref: Any, ctx: Any) -> Any:
        out = orig(c, ref, ctx)
        m = ROW.search(c.text)
        if c.chunk_kind != "table_row" or not m or int(m.group(1)) >= rows:
            return out
        if fail:
            return replace(out, is_quarantined=True, quarantine_reason="enrichment_failed: test")
        marker = {"value": NEXT, "method": "test", "confidence": 1.0}
        return replace(out, provenance=out.provenance | {"test_marker": marker})

    monkeypatch.setattr(run_mod, "enrich", enrich)
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", NEXT)


async def re_enrich(
    engines: Any, d: Any, source: UUID, mode: str = "re_enrich", now: datetime | None = None
) -> tuple[UUID, IngestResult]:
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, mode)
    return started.run_id, await run_ingest(d, started.run_id, now)


async def ledger(engines: Any, source: UUID, where: str = "true") -> list[Any]:
    return await q(
        engines,
        "SELECT chunk_id, slot_key, chunk_hash, state, revision, lineage_id, superseded_by,"
        " retired_at, enrichment_version, provenance ? 'test_marker' AS marked"
        f" FROM chunk_ledger WHERE source_id = :s AND {where} ORDER BY slot_key, revision",
        s=source,
    )


async def test_re_enrich_supersedes_in_one_transaction_one_live_per_slot(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    before = await ledger(engines, source, "state = 'live'")
    changing(monkeypatch, 5)
    _, result = await re_enrich(engines, d, source)
    assert (result.outcome, result.inserted, result.retired) == ("ok", 5, 5)
    live = await ledger(engines, source, "state = 'live'")
    assert len(live) == len(before) and len({r.slot_key for r in live}) == len(live)
    old = {r.chunk_id: r for r in before}
    for gone in await ledger(engines, source, "state = 'retired'"):
        new = next(r for r in live if r.chunk_id == gone.superseded_by)
        assert gone.chunk_id in old and gone.retired_at is not None
        assert (new.chunk_hash, new.slot_key, new.lineage_id) == (
            gone.chunk_hash,
            gone.slot_key,
            gone.lineage_id,
        )
        assert (new.revision, new.marked, new.enrichment_version) == (2, True, NEXT)


async def test_re_enrich_carries_the_vector_and_embeds_nothing(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    vectors = "SELECT embedding::text, embedding_model FROM vector_store v JOIN chunk_ledger c"
    vectors += " USING (chunk_id) WHERE c.source_id = :s AND c.slot_key = :k"
    (slot,) = [r.slot_key for r in await ledger(engines, source, "text LIKE '%Row 0 %'")]
    was = await one(engines, vectors, s=source, k=slot)
    embedded = len(d.gateway.embed_calls)
    changing(monkeypatch, 5)
    await re_enrich(engines, d, source)
    assert len(d.gateway.embed_calls) == embedded
    assert await one(engines, vectors, s=source, k=slot) == was
    (n,) = await one(
        engines,
        "SELECT count(*) FROM chunk_ledger c LEFT JOIN vector_store v USING (chunk_id)"
        " WHERE c.source_id = :s AND c.state = 'live' AND v.chunk_id IS NULL",
        s=source,
    )
    assert n == 0  # live means a vector


async def test_re_enrich_carries_the_vector_of_every_generation(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A chunk holds one vector per embedding generation (ADR 0053). Its next revision carries each,
    so the generation read now never loses its vector (2026-12-12: a re-enrich carried one row, e1,
    and 34 re-enriched chunks of the dev corpus had no vector under e3)."""
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    (slot,) = [r.slot_key for r in await ledger(engines, source, "text LIKE '%Row 0 %'")]
    live = " FROM vector_store v JOIN chunk_ledger c USING (chunk_id)"
    live += " WHERE c.source_id = :s AND c.slot_key = :k AND c.state = 'live'"
    older = "SELECT write_chunk_vector(v.chunk_id, v.embedding::text, v.embedding_model, 'e-older',"
    older += " 'Row 0', v.corpus_epoch)" + live
    async with plain_session(engines[DbRole.GLOBAL]) as s:  # the role that writes vectors
        await s.execute(text(older), {"s": source, "k": slot})
    gens = "SELECT v.embedding_version, v.embedding::text, v.embedding_model" + live
    was = sorted(await q(engines, gens, s=source, k=slot))
    assert [g[0] for g in was] == sorted(["e-older", settings.embedding_version])
    changing(monkeypatch, 5)
    _, result = await re_enrich(engines, d, source)
    assert result.outcome == "ok"
    assert sorted(await q(engines, gens, s=source, k=slot)) == was


async def test_an_unchanged_enrichment_is_kept_and_marked_current(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    before = {r.chunk_id for r in await ledger(engines, source, "state = 'live'")}
    changing(monkeypatch, 5)
    await re_enrich(engines, d, source)
    kept = await ledger(engines, source, "state = 'live' AND revision = 1")
    assert {r.chunk_id for r in kept} <= before and len(kept) == len(before) - 5
    assert {r.enrichment_version for r in kept} == {NEXT}


async def test_a_failed_re_enrichment_leaves_the_live_chunk_as_it_was(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enrichment failure is quarantine, never nulls (invariant 6), and a quarantined replacement
    never retires its predecessor (invariant 3): nothing is written for it at all."""
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    before = await ledger(engines, source, "state = 'live'")
    changing(monkeypatch, 3, fail=True)
    _, result = await re_enrich(engines, d, source)
    assert (result.outcome, result.inserted, result.retired) == ("ok", 0, 0)
    after = await ledger(engines, source)
    assert [r.chunk_id for r in after] == [r.chunk_id for r in before]
    failed = [r for r in after if r.enrichment_version != NEXT]
    assert len(failed) == 3  # left for the next re-enrich


async def test_over_30_percent_halts_and_stores_nothing(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    before = await ledger(engines, source)
    changing(monkeypatch, 20)
    run, result = await re_enrich(engines, d, source)
    assert result.outcome == "halted"
    assert await ledger(engines, source) == before
    row = await one(
        engines,
        "SELECT r.proposed_diff, r.enrichment_version, s.status FROM ingestion_runs r"
        " JOIN sources_registry s USING (source_id) WHERE r.run_id = :r",
        r=run,
    )
    assert (row[0]["replaced"], row[0]["to_embed"], row[0]["absent"]) == (20, 0, 0)
    assert (row[1], row[2]) == (NEXT, "halted")


async def _approve(engines: Any, run: UUID) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await release_repo.touch_review(s, run, "reviewer-test", "approved")
        halted = await release_repo.fetch_halted_run(s, run)
        assert halted is not None
        return await release_repo.insert_release_run(s, halted, run)


async def test_a_released_re_enrich_applies_what_was_reviewed(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, 20)
    run, _ = await re_enrich(engines, d, source)
    result = await run_ingest(d, await _approve(engines, run))
    assert (result.outcome, result.retired) == ("ok", 20)
    (status,) = await one(engines, "SELECT status FROM sources_registry WHERE source_id = :s",
                          s=source)  # fmt: skip
    assert status == "active"


async def test_a_release_under_another_enrichment_version_is_drift(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Approve X, apply Y: the reviewer saw one enrichment version, the worker now runs another."""
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, 20)
    run, _ = await re_enrich(engines, d, source)
    release = await _approve(engines, run)
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", "e-test-later")
    result = await run_ingest(d, release)
    assert (result.outcome, result.halt_reason) == ("halted", "release_drift")
    assert len(await ledger(engines, source, "state = 'retired'")) == 0


async def test_a_re_enrich_release_under_another_reader_version_is_drift(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0052: re-enrich's own drift check compares the reader version too."""
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, 20)
    run, _ = await re_enrich(engines, d, source)
    release = await _approve(engines, run)
    await x(engines, "UPDATE ingestion_runs SET reader_version = 'r-older',"
            " reader_counts = '{}'::jsonb WHERE run_id = :r", r=run)  # fmt: skip
    result = await run_ingest(d, release)
    assert (result.outcome, result.halt_reason) == ("halted", "release_drift")
    assert len(await ledger(engines, source, "state = 'retired'")) == 0


async def test_start_re_enrich_refuses_a_disabled_source(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    await x(
        engines, "UPDATE sources_registry SET status = 'disabled' WHERE source_id = :s", s=source
    )
    with pytest.raises(TriggerError) as refused:
        await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, "re_enrich")
    assert refused.value.code == "re_enrich_source_disabled"


async def test_start_re_enrich_refuses_a_halted_source(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    await x(engines, "UPDATE sources_registry SET status = 'halted' WHERE source_id = :s", s=source)
    with pytest.raises(TriggerError) as refused:
        await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, "re_enrich")
    assert refused.value.code == "re_enrich_source_halted"


async def test_re_enrich_refuses_changed_versions(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import core.chunking.version as cv

    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    monkeypatch.setattr(cv, "CHUNKER_VERSION", "c-test-next")
    _, result = await re_enrich(engines, d, source)
    assert (result.outcome, result.halt_reason) == ("error", "re_enrich_versions_differ")


async def test_re_enrich_refuses_content_that_differs(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.g2c_release_helpers import edited_document

    docs = read_pdf_from(monkeypatch)
    d, source, _ = await ingested(engines, settings, docs)
    docs[b"v1"] = edited_document(42, 3)  # the same bytes now read otherwise, same versions
    asked = len(d.gateway.calls)
    _, result = await re_enrich(engines, d, source)
    assert (result.outcome, result.halt_reason) == ("error", "re_enrich_content_differs")
    assert len(d.gateway.calls) == asked  # refused before any model call


def later(minutes: int) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


async def failed_ingest(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch, rows: int
) -> tuple[Any, UUID]:
    orig = run_mod.enrich
    changing(monkeypatch, rows, fail=True)  # the provider fails these rows on the first crawl
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    monkeypatch.setattr(run_mod, "enrich", orig)  # and is back
    return d, source


async def test_a_version_bump_that_changes_nothing_supersedes_nothing(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What enrichment wrote, read back, equals what it would write again: the comparison is exact,
    so the halt counts real changes only."""
    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", NEXT)
    _, result = await re_enrich(engines, d, source)
    assert (result.outcome, result.inserted, result.retired) == ("ok", 0, 0)
    assert result.touched == len(await ledger(engines, source, "state = 'live'"))


async def test_a_re_enrich_halt_can_be_approved(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Approve cannot re-derive a hash diff here (a re-enrich changes no hash): it checks that the
    enrichment the reviewer saw is the one deployed, and the release run checks the counts."""
    from core.release import decide

    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, 20)
    run, _ = await re_enrich(engines, d, source)
    release = await decide(
        engines[DbRole.SERVICE], d.store, settings, Enqueued(),
        run_id=run, decision="approve", actor="reviewer-test", note="scope fix",
    )  # fmt: skip
    assert release is not None
    assert (await run_ingest(d, release)).retired == 20


async def test_a_re_enrich_halt_is_not_approved_under_another_enrichment_version(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.models.release import ReleaseError
    from core.release import decide

    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    changing(monkeypatch, 20)
    run, _ = await re_enrich(engines, d, source)
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", "e-test-later")
    with pytest.raises(ReleaseError) as refused:
        await decide(
            engines[DbRole.SERVICE], d.store, settings, Enqueued(),
            run_id=run, decision="approve", actor="reviewer-test", note="scope fix",
        )  # fmt: skip
    assert refused.value.code == "drift"


async def test_fetch_run_changes_counts_what_a_run_inserted_and_retired(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the batch runner stops on (ops/rebaseline.py): a run's own inserts and retirements."""
    from core.db.repositories.runs import fetch_run_changes

    d, source, _ = await ingested(engines, settings, read_pdf_from(monkeypatch))
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", NEXT)
    quiet, _ = await re_enrich(engines, d, source)
    changing(monkeypatch, 5)
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", NEXT + "2")
    loud, result = await re_enrich(engines, d, source)
    assert (result.outcome, result.inserted) == ("ok", 5)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = await fetch_run_changes(s, [quiet, loud])
    assert got == {quiet: (0, 0, 0), loud: (5, 5, 0)}
