"""Enrich-retry through the worker path, and its schedule (ADR 0044). A chunk quarantined because
enrichment failed is re-derived from the stored bytes and tried again, later each time, then given to a
person. It is never halted: it retires nothing live. Synthetic tables only ("Row 7")."""

from datetime import timedelta
from typing import Any

import pytest

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.ops import fetch_ops_rows
from core.ingest import run_ingest
from tests.g2c_release_helpers import Enqueued, one, q
from tests.integration.test_re_enrich import changing, failed_ingest, later, ledger, re_enrich

pytestmark = pytest.mark.integration


async def test_enrich_retry_makes_a_failed_chunk_live_with_a_vector(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source = await failed_ingest(engines, settings, monkeypatch, 3)
    assert len(await ledger(engines, source, "state = 'quarantined'")) == 3
    embedded = sum(d.gateway.embed_calls)
    _, result = await re_enrich(engines, d, source, "enrich_retry", later(30))
    assert (result.outcome, result.inserted) == ("ok", 3)
    assert sum(d.gateway.embed_calls) - embedded == 3
    assert await ledger(engines, source, "state = 'quarantined'") == []
    (n,) = await one(
        engines,
        "SELECT count(*) FROM chunk_ledger c LEFT JOIN vector_store v USING (chunk_id)"
        " WHERE c.source_id = :s AND c.state = 'live' AND v.chunk_id IS NULL",
        s=source,
    )
    assert n == 0


async def test_enrich_retry_is_never_halted(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It retires nothing that was live: it makes quarantined chunks live. A gateway outage that
    quarantined half a document must not halt its own repair."""
    d, source = await failed_ingest(engines, settings, monkeypatch, 25)
    _, result = await re_enrich(engines, d, source, "enrich_retry", later(30))
    assert (result.outcome, result.inserted) == ("ok", 25)


async def test_a_chunk_not_yet_due_is_not_retried(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source = await failed_ingest(engines, settings, monkeypatch, 3)
    _, result = await re_enrich(engines, d, source, "enrich_retry", later(1))
    assert (result.outcome, result.inserted) == ("ok", 0)


async def test_a_failed_retry_waits_longer_and_then_goes_to_review(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    d, source = await failed_ingest(engines, settings, monkeypatch, 1)
    changing(monkeypatch, 1, fail=True)  # still failing
    s = d.settings
    base, now = timedelta(seconds=s.enrich_retry_base_seconds), later(0)
    waits: list[timedelta] = []
    for _ in range(s.enrich_retry_max_attempts):
        now += base * 2 ** len(waits) + timedelta(seconds=1)
        _, result = await re_enrich(engines, d, source, "enrich_retry", now)
        assert result.outcome == "ok"
        row = await one(engines, "SELECT enrich_attempts, next_enrich_at, enrich_given_up_at"
                        " FROM chunk_ledger WHERE source_id = :s AND state = 'quarantined'",
                        s=source)  # fmt: skip
        if row[2] is not None:
            break
        waits.append(row[1] - now)
    assert waits == [base * 2 ** (n + 1) for n in range(len(waits))]
    assert row[0] == s.enrich_retry_max_attempts and row[2] is not None
    async with plain_session(engines[DbRole.SERVICE]) as session:
        review = await fetch_ops_rows(session, "review", 500, 0, 0.5)
    (mine,) = [r for r in review if r["source_id"] == source]
    assert mine["review_chunks"] == 1
    _, result = await re_enrich(engines, d, source, "enrich_retry", now + timedelta(days=30))
    assert result.inserted == 0  # given up: a person looks at it, no run retries it


async def test_a_retry_run_takes_at_most_its_cap(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A corpus-wide failure must not become a retry storm: the rest waits for the next run."""
    d, source = await failed_ingest(engines, settings, monkeypatch, 3)
    d.settings = d.settings.model_copy(update={"enrich_retry_max_chunks": 2})
    _, result = await re_enrich(engines, d, source, "enrich_retry", later(30))
    assert (result.outcome, result.inserted) == ("ok", 2)
    assert len(await ledger(engines, source, "state = 'quarantined'")) == 1


async def test_the_tick_starts_a_retry_run_for_a_due_source_as_the_global_worker(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retry is the schedule's, not an operator's: it only ever touches chunks already failed."""
    from core.ingest_trigger import start_due_retries

    d, source = await failed_ingest(engines, settings, monkeypatch, 3)
    enqueued = Enqueued()
    started = await start_due_retries(engines[DbRole.GLOBAL], enqueued, d.settings, later(30))
    rows = await q(engines, "SELECT run_id, mode FROM ingestion_runs WHERE source_id = :s"
                   " AND mode <> 'normal'", s=source)  # fmt: skip
    mine = [r for r, mode in rows if mode == "enrich_retry"]
    assert len(rows) == len(mine) == 1 and mine[0] in started
    assert mine[0] in [r for r, _ in enqueued.calls]
    assert (await run_ingest(d, mine[0], later(30))).inserted == 3


async def test_the_tick_skips_a_source_that_is_busy_and_starts_nothing_twice(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.ingest_trigger import start_due_retries

    d, source = await failed_ingest(engines, settings, monkeypatch, 3)
    first = await start_due_retries(engines[DbRole.GLOBAL], Enqueued(), d.settings, later(30))
    again = await start_due_retries(engines[DbRole.GLOBAL], Enqueued(), d.settings, later(30))
    runs = await q(engines, "SELECT run_id FROM ingestion_runs WHERE source_id = :s"
                   " AND mode = 'enrich_retry'", s=source)  # fmt: skip
    assert len(runs) == 1 and runs[0][0] in first and runs[0][0] not in again
