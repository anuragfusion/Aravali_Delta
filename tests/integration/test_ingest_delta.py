"""The delta engine against real Postgres, through the least-privileged ingest role.

Chunk text is obviously synthetic ("rule 3"): these tests check bookkeeping, not appetite.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories.runs import insert_run
from core.hashing.apply import SourceBusyError, ingest
from core.hashing.hashes import chunk_hash, content_hash, raw_hash
from core.models.context import TenantContext
from core.models.ingest import IncomingChunk, IngestRequest, IngestResult
from core.models.runs import Queue
from tests.factories import make_source, make_tenant
from tests.vectors import EMB, vectors_for

pytestmark = pytest.mark.integration
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def chunk(i: int, body: str | None = None, **over: Any) -> IncomingChunk:
    path = f"Doc > key:{i}"
    t = body or f"rule {i}"
    kw: dict[str, Any] = {
        "chunk_hash": chunk_hash(t, path),
        "slot_key": f"slot-{i}",
        "stable_path": path,
        "display_path": path,
        "ordinal": i,
        "text": t,
        "token_count": 2,
        "chunk_kind": "prose",
        "authority_type": "agency_sop",
        "jurisdiction_mode": "unknown",
        "provenance": {"scope_resolution": {"value": "unknown"}},
    }
    return IncomingChunk(**(kw | over))


class Crawler:
    def __init__(self, engines: Any, settings: Settings, tenant: str, source: UUID) -> None:
        self.engines, self.settings, self.tenant, self.source = engines, settings, tenant, source
        self.etag = 0

    async def run(
        self, chunks: list[IncomingChunk], now: datetime = T0, **opts: Any
    ) -> tuple[IngestResult, UUID]:
        """opts: version, not_modified, body (content), raw (bytes identity)."""
        version, body, raw = opts.get("version", "p1"), opts.get("body"), opts.get("raw")
        run_id = uuid4()
        async with plain_session(self.engines[DbRole.SERVICE]) as s:
            await insert_run(
                s,
                run_id=run_id,
                tenant_id=self.tenant,
                queue=Queue.TENANT,
                trace_id=uuid4(),
                source_object_key=f"runs/{run_id}",
                source_id=self.source,
            )
        text_blob = body if body is not None else "|".join(c.chunk_hash for c in chunks)
        req = IngestRequest(
            run_id,
            self.source,
            raw_hash((raw or text_blob).encode()),
            content_hash(text_blob),
            tuple(chunks),
            version,
            "n1",
            now,
            not_modified=opts.get("not_modified", False),
            etag=f"e{now.timestamp()}",
            vectors=opts.get("vectors", vectors_for(chunks)),
            embedding=opts.get("embedding", EMB),
            can_express_decline=opts.get("can_express_decline"),
            rebaseline=opts.get("rebaseline", False),
            shapes=opts.get("shapes", ()),
        )
        async with tenant_session(self.engines[DbRole.TENANT], TenantContext(self.tenant)) as s:
            return await ingest(s, req, self.settings), run_id

    async def rows(self, sql: str, **p: Any) -> list[Any]:
        async with plain_session(self.engines[DbRole.SERVICE]) as s:
            return list((await s.execute(text(sql), {"s": self.source, **p})).all())

    async def count(self, where: str = "true") -> int:
        r = await self.rows(f"SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND {where}")
        return int(r[0][0])


async def crawler(engines: Any, settings: Settings, source_type: str = "carrier_site") -> Crawler:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        source = await make_source(s, tenant, source_type)
    return Crawler(engines, settings, tenant, source)


async def test_ingesting_twice_writes_nothing_the_second_time(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    chunks = [chunk(i) for i in range(5)]
    first, _ = await c.run(chunks)
    assert (first.outcome, first.inserted) == ("ok", 5)
    docs_before, epoch_before = (
        await c.rows("SELECT count(*) FROM documents WHERE source_id = :s"),
        await c.rows("SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=c.tenant),
    )
    second, run2 = await c.run(chunks, T0 + timedelta(hours=1))
    assert (second.outcome, second.inserted, second.retired) == ("noop", 0, 0)
    assert await c.rows("SELECT count(*) FROM documents WHERE source_id = :s") == docs_before
    assert (
        await c.rows("SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=c.tenant)
        == epoch_before
    )
    assert (await c.rows("SELECT outcome FROM ingestion_runs WHERE run_id = :r", r=run2))[0][
        0
    ] == "noop"


async def test_a_regenerated_file_with_identical_content_is_also_a_noop(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    chunks = [chunk(i) for i in range(3)]
    await c.run(chunks, body="same body", raw="bytes v1")
    res, _ = await c.run(chunks, T0 + timedelta(hours=1), body="same body", raw="bytes v2")
    assert res.outcome == "noop"


async def test_an_edit_writes_exactly_one_new_chunk_and_supersedes_the_old(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    edited = [*base[:4], chunk(4, "rule 4 changed"), *base[5:]]
    res, _ = await c.run(edited, T0 + timedelta(hours=1))
    assert (res.outcome, res.inserted, res.retired) == ("ok", 1, 1)
    old, new = await c.rows(
        "SELECT chunk_id, state, revision, lineage_id, superseded_by FROM chunk_ledger "
        "WHERE source_id = :s AND slot_key = 'slot-4' ORDER BY revision"
    )
    assert (old.state, new.state, old.revision, new.revision) == ("retired", "live", 1, 2)
    assert old.lineage_id == new.lineage_id and old.superseded_by == new.chunk_id
    assert await c.count() == 11  # nothing deleted; the old row is still there


async def test_a_mass_change_halts_and_stores_nothing(engines: Any, settings: Settings) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(30)]
    await c.run(base)
    garbled = [chunk(i, f"garbled {i}") if i < 12 else base[i] for i in range(30)]
    res, run = await c.run(garbled, T0 + timedelta(days=1))
    assert res.outcome == "halted" and "12 of 30" in (res.halt_reason or "")
    assert await c.count() == 30 and await c.count("state = 'live'") == 30
    (src,) = await c.rows("SELECT status, etag FROM sources_registry WHERE source_id = :s")
    assert (
        src.status == "halted" and src.etag == f"e{T0.timestamp()}"
    )  # the halted run's etag was NOT stored
    assert (await c.rows("SELECT count(*) FROM documents WHERE source_id = :s"))[0][0] == 1
    (r,) = await c.rows(
        "SELECT outcome, halt_reason, proposed_diff FROM ingestion_runs WHERE run_id = :r", r=run
    )
    assert r.outcome == "halted" and r.proposed_diff["replaced"] == 12


async def test_a_halted_source_is_not_re_crawled_until_reviewed(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(30)]
    await c.run(base)
    await c.run([chunk(i, f"g{i}") for i in range(30)], T0 + timedelta(days=1))
    res, _ = await c.run(base, T0 + timedelta(days=2))
    assert res.outcome == "halted" and "pending review" in (res.halt_reason or "")


async def test_a_single_crawl_never_retires_and_two_independent_crawls_do(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    gone = base[:9]  # chunk 9 is absent
    await c.run(gone, T0 + timedelta(days=1))
    assert await c.count("state = 'live'") == 10  # one absence: still live
    await c.run(
        gone, T0 + timedelta(days=1, minutes=5), not_modified=True
    )  # too soon: counts for nothing
    assert await c.count("state = 'live'") == 10
    res, _ = await c.run(gone, T0 + timedelta(days=3), not_modified=True)  # a 304 confirms absence
    assert res.retired == 1 and await c.count("state = 'retired'") == 1
    assert await c.count() == 10  # retired, never deleted


async def test_the_spacing_window_runs_from_the_first_absence_not_from_the_last_crawl(
    engines: Any, settings: Settings
) -> None:
    """Spacing is 6 h (crawl_interval_seconds). Absent at t, again at t+4h (too soon: waits and must
    leave first_absent_at alone), then at t+8h: 8 h after the first absence but only 4 h after the
    last crawl. If a crawl reset the clock, a source crawled more often than the spacing would never
    retire anything, and nothing would ever say so (owner, 2026-12-10)."""
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    gone = base[:9]
    first = T0 + timedelta(days=1)
    await c.run(gone, first)
    await c.run(gone, first + timedelta(hours=4), not_modified=True)
    (row,) = await c.rows(
        "SELECT first_absent_at, pending_retire_count FROM chunk_ledger "
        "WHERE source_id = :s AND chunk_hash = :h",
        h=base[9].chunk_hash,
    )
    assert (row[0], row[1]) == (first, 1)  # the wait wrote nothing
    res, _ = await c.run(gone, first + timedelta(hours=8), not_modified=True)
    assert res.retired == 1 and await c.count("state = 'live'") == 9


async def test_a_parser_version_change_between_absences_resets_the_count(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    await c.run(base[:9], T0 + timedelta(days=1))
    await c.run(base[:9], T0 + timedelta(days=3), version="p2", not_modified=True)
    assert await c.count("state = 'live'") == 10
    (row,) = await c.rows(
        "SELECT pending_retire_count, absent_parser_version FROM chunk_ledger "
        "WHERE source_id = :s AND slot_key = 'slot-9'"
    )
    assert (row[0], row[1]) == (1, "p2")


async def test_seeing_a_pending_chunk_again_resets_its_count(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    await c.run(base[:9], T0 + timedelta(days=1))
    await c.run(base, T0 + timedelta(days=2))  # reappears: hash matches a live row
    (row,) = await c.rows(
        "SELECT pending_retire_count FROM chunk_ledger WHERE source_id = :s AND slot_key = 'slot-9'"
    )
    assert row[0] == 0


async def test_a_quarantined_replacement_never_retires_its_predecessor(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    bad = chunk(3, "rule 3 new", is_quarantined=True, quarantine_reason="enrichment_failed")
    edited = [*base[:3], bad, *base[4:]]
    res, _ = await c.run(edited, T0 + timedelta(hours=1))
    assert res.retired == 0
    (old,) = await c.rows(
        "SELECT state, is_stale FROM chunk_ledger WHERE source_id = :s AND state = 'live' AND slot_key = 'slot-3'"
    )
    assert (old.state, old.is_stale) == ("live", True)
    assert await c.count("state = 'quarantined'") == 1
    await c.run(edited, T0 + timedelta(hours=9), body="x")  # the same bad chunk keeps arriving
    assert await c.count("state = 'quarantined'") == 1  # no duplicate quarantine row


async def test_chunks_that_cannot_be_live_are_quarantined_with_a_reason_not_nulls(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run(
        [
            chunk(0, jurisdiction_mode=None),
            chunk(1, authority_type="carrier_to_agency"),
            chunk(2),
        ]
    )
    rows = {
        r.slot_key: r
        for r in await c.rows(
            "SELECT slot_key, state, quarantine_reason FROM chunk_ledger WHERE source_id = :s"
        )
    }
    assert (rows["slot-0"].state, rows["slot-0"].quarantine_reason) == (
        "quarantined",
        "enrichment_missing",
    )
    assert rows["slot-1"].quarantine_reason == "awaiting_human_confirmation"  # invariant 19
    assert rows["slot-2"].state == "live"


async def test_an_upload_revision_retires_what_the_newer_upload_omits(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings, "upload")
    base = [chunk(i) for i in range(10)]
    await c.run(base)
    res, _ = await c.run(base[:9], T0 + timedelta(minutes=1))
    assert res.retired == 1  # a removed prohibition must stop applying now


async def test_two_overlapping_crawls_of_one_source_cannot_both_run(
    engines: Any, settings: Settings
) -> None:
    from core.db.repositories.sources import fetch_try_source_lock

    c = await crawler(engines, settings)
    async with plain_session(engines[DbRole.SERVICE]) as holder:
        assert await fetch_try_source_lock(holder, c.source)
        with pytest.raises(SourceBusyError):
            await c.run([chunk(0)])


async def test_a_tenant_write_bumps_only_that_tenants_epoch(
    engines: Any, settings: Settings
) -> None:
    a, b = await crawler(engines, settings), await crawler(engines, settings)
    await a.run([chunk(0)])
    assert (await a.rows("SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=a.tenant))[0][
        0
    ] == 1
    assert await b.rows("SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=b.tenant) == []


async def test_a_stable_login_wall_cannot_retire_a_small_source(
    engines: Any, settings: Settings
) -> None:
    """3 live chunks is below the halt floor. The login page replaces everything, and a second
    identical crawl a day later must not be able to confirm it."""
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(3)]
    await c.run(base)
    wall = [chunk(99, "Please sign in", slot_key="login")]
    first, run = await c.run(wall, T0 + timedelta(days=1))
    assert first.outcome == "halted" and "every one of 3" in (first.halt_reason or "")
    second, _ = await c.run(wall, T0 + timedelta(days=3))  # still the wall, well past the spacing
    assert second.outcome == "halted"
    assert await c.count("state = 'live'") == 3 and await c.count("state = 'retired'") == 0
    assert await c.count("pending_retire_count > 0") == 0  # not even a first absence was recorded
    (r,) = await c.rows("SELECT proposed_diff FROM ingestion_runs WHERE run_id = :r", r=run)
    assert r.proposed_diff["absent"] == 3


COUNTS = "SELECT chunks_inserted, chunks_retired, leftovers_superseded FROM ingestion_runs WHERE run_id = :r"


async def test_a_run_records_what_it_inserted_and_retired(engines: Any, settings: Settings) -> None:
    """The run's own record says what it did (migration 0032): never inferred from timestamps. A
    noop and a halted run record 0, not NULL: NULL is a run from before the counts existed."""
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(30)]
    _, first = await c.run(base, raw="v1")
    edited = [chunk(i, f"rule {i} edited") if i < 2 else base[i] for i in range(30)]
    _, ok = await c.run(edited, T0 + timedelta(hours=1), raw="v2")
    _, noop = await c.run(edited, T0 + timedelta(hours=2), raw="v2")
    mass = [chunk(i, f"rule {i} rewritten") if i < 20 else base[i] for i in range(30)]
    _, halted = await c.run(mass, T0 + timedelta(hours=3), raw="v3")
    got = {run: tuple((await c.rows(COUNTS, r=run))[0]) for run in (first, ok, noop, halted)}
    assert got == {first: (30, 0, 0), ok: (2, 2, 0), noop: (0, 0, 0), halted: (0, 0, 0)}


async def test_run_counts_are_recorded_together(engines: Any, settings: Settings) -> None:
    """All three or none: a run with one count and not the others is a partial record."""
    from sqlalchemy.exc import IntegrityError

    c = await crawler(engines, settings)
    _, run = await c.run([chunk(0)], raw="v1")
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text("UPDATE ingestion_runs SET leftovers_superseded = NULL WHERE run_id = :r"),
                {"r": run},
            )
