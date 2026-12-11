"""Re-baseline (docs/04, ADR 0040; invariant 3 as amended 2026-12-08): the SAME bytes read again under a
new parser or normaliser version. The carrier changed nothing; we did. So it is exempt from the 30% halt
and from nothing else: an absent chunk is not retired in its run (a new chunker is the least trusted
moment to drop content), the vanish halt stays, and it is refused when the bytes changed, when the
versions did not, or when the source waits for a review. Synthetic text only ("rule 3")."""

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import release as release_repo
from core.models.ingest import IncomingChunk, RebaselineRefused
from tests.integration.test_ingest_delta import T0, Crawler, chunk, crawler

pytestmark = pytest.mark.integration
RAW = "the same bytes"
DAY = timedelta(days=1)


async def based(
    engines: Any, settings: Settings, n: int = 30
) -> tuple[Crawler, list[IncomingChunk]]:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(n)]
    res, _ = await c.run(base, raw=RAW)
    assert res.outcome == "ok"
    return c, base


def reread(base: list[IncomingChunk], changed: int) -> list[IncomingChunk]:
    """What a new chunker makes of the same bytes: the first `changed` chunks read differently."""
    return [
        chunk(i, f"rule {i} as the new chunker reads it") if i < changed else base[i]
        for i in range(len(base))
    ]


async def rebaseline(c: Crawler, chunks: list[IncomingChunk], **opts: Any) -> Any:
    opts = {"raw": RAW, "version": "p2", "rebaseline": True} | opts
    res, _ = await c.run(chunks, opts.pop("now", T0 + DAY), **opts)
    return res


async def test_a_rebaseline_on_unchanged_bytes_under_a_new_chunker_does_not_halt(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    res = await rebaseline(c, reread(base, 20))  # 20 of 30 replaced: a normal run halts at 30%
    assert (res.outcome, res.inserted, res.retired) == ("ok", 20, 20)
    assert await c.count("state = 'live'") == 30
    (src,) = await c.rows("SELECT status FROM sources_registry WHERE source_id = :s")
    assert src.status != "halted"


async def test_without_the_mode_the_same_change_on_new_bytes_still_halts(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    res = await rebaseline(c, reread(base, 20), raw="other bytes", rebaseline=False)
    assert res.outcome == "halted" and "20 of 30" in (res.halt_reason or "")


async def test_a_normal_run_on_the_same_bytes_never_reaches_the_new_chunker(
    engines: Any, settings: Settings
) -> None:
    """Why the mode exists: Gate 1 sees the same bytes and stops, whatever the chunker would say."""
    c, base = await based(engines, settings)
    res = await rebaseline(c, reread(base, 20), rebaseline=False)
    assert (res.outcome, res.inserted) == ("noop", 0)


async def test_a_rebaseline_never_retires_an_absent_chunk(engines: Any, settings: Settings) -> None:
    c, base = await based(engines, settings)
    res = await rebaseline(c, base[:20])  # 10 chunks the new chunker no longer makes
    assert (res.outcome, res.retired) == ("ok", 0)
    assert await c.count("state = 'live'") == 30
    pending = await c.rows(
        "SELECT pending_retire_count, absent_parser_version FROM chunk_ledger "
        "WHERE source_id = :s AND state = 'live' AND pending_retire_count > 0"
    )
    assert len(pending) == 10 and all((p[0], p[1]) == (1, "p2") for p in pending)


async def test_a_later_spaced_crawl_confirms_a_rebaseline_absence(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    await rebaseline(c, base[:21])  # 9 of 30 absent: 30%, the most a confirming crawl may retire
    later = T0 + DAY + timedelta(seconds=settings.crawl_interval_seconds + 60)
    res, _ = await c.run(base[:21], later, raw=RAW, version="p2")  # a normal crawl: Gate 1
    assert (res.outcome, res.retired) == ("noop", 9)
    assert await c.count("state = 'live'") == 21 and await c.count() == 30  # retired, not deleted


async def test_a_replaced_slot_carries_lineage_and_is_superseded(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    await rebaseline(c, reread(base, 20))
    old, new = await c.rows(
        "SELECT chunk_id, state, revision, lineage_id, superseded_by FROM chunk_ledger "
        "WHERE source_id = :s AND slot_key = 'slot-0' ORDER BY revision"
    )
    assert (old.state, new.state, old.revision, new.revision) == ("retired", "live", 1, 2)
    assert old.lineage_id == new.lineage_id and old.superseded_by == new.chunk_id


async def test_an_unchanged_chunk_keeps_its_id_and_vector(engines: Any, settings: Settings) -> None:
    c, base = await based(engines, settings)
    sql = "SELECT chunk_id FROM chunk_ledger WHERE source_id = :s AND slot_key = 'slot-25'"
    ((before,),) = await c.rows(sql)
    await rebaseline(c, reread(base, 20))
    ((after,),) = await c.rows(sql)
    vectors = await c.rows("SELECT count(*) FROM vector_store WHERE chunk_id = :c", c=before)
    assert after == before and vectors[0][0] == 1


async def test_a_rebaseline_reuses_the_document_and_updates_can_express_decline(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    ((first,),) = await c.rows("SELECT document_id FROM documents WHERE source_id = :s")
    await rebaseline(c, reread(base, 20), can_express_decline=False)
    docs = await c.rows(
        "SELECT document_id, superseded_by, can_express_decline FROM documents WHERE source_id = :s"
    )
    assert [(d.document_id, d.superseded_by, d.can_express_decline) for d in docs] == [
        (first, None, False)
    ]
    elsewhere = await c.rows(
        "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND state = 'live'"
        " AND last_seen_document_id <> :d",
        d=first,
    )
    assert elsewhere[0][0] == 0


async def test_a_quarantined_replacement_in_a_rebaseline_never_retires_its_predecessor(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings, n=10)
    bad = chunk(3, "rule 3 new", is_quarantined=True, quarantine_reason="enrichment_failed")
    res = await rebaseline(c, [*base[:3], bad, *base[4:]])
    assert res.retired == 0
    live = await c.rows(
        "SELECT is_stale FROM chunk_ledger WHERE source_id = :s AND state = 'live' AND slot_key = 'slot-3'"
    )
    assert live == [(True,)]


async def test_a_rebaseline_whose_bytes_changed_is_refused_and_stores_nothing(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    with pytest.raises(RebaselineRefused, match="rebaseline_bytes_changed"):
        await rebaseline(c, reread(base, 20), raw="other bytes")
    assert await c.count() == 30
    assert (await c.rows("SELECT count(*) FROM documents WHERE source_id = :s"))[0][0] == 1


async def test_a_rebaseline_under_the_same_versions_is_refused(
    engines: Any, settings: Settings
) -> None:
    c, base = await based(engines, settings)
    with pytest.raises(RebaselineRefused, match="rebaseline_same_versions"):
        await rebaseline(c, reread(base, 20), version="p1")
    assert await c.count() == 30


async def test_a_rebaseline_when_only_the_reader_version_changed_is_not_refused(
    engines: Any, settings: Settings
) -> None:
    """Invariant 3: a parser, normaliser OR reader version change is a re-baseline (ADR 0052)."""
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(30)]
    assert (await c.run(base, raw=RAW, reader_version="r1"))[0].outcome == "ok"
    res = await rebaseline(c, reread(base, 20), version="p1", reader_version="r2")
    assert res.outcome == "ok"
    ((rv,),) = await c.rows(
        "SELECT reader_version FROM ingestion_runs WHERE source_id = :s AND outcome = 'ok' "
        "ORDER BY finished_at DESC LIMIT 1"
    )
    assert rv == "r2"


async def test_a_rebaseline_under_the_same_parser_normaliser_and_reader_version_is_refused(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = [chunk(i) for i in range(30)]
    assert (await c.run(base, raw=RAW, reader_version="r1"))[0].outcome == "ok"
    with pytest.raises(RebaselineRefused, match="rebaseline_same_versions"):
        await rebaseline(c, reread(base, 20), version="p1", reader_version="r1")
    assert await c.count() == 30


async def test_a_noop_crawl_under_the_new_version_does_not_block_the_rebaseline(
    engines: Any, settings: Settings
) -> None:
    """After a deploy the first crawl hits Gate 1 and records the new version while writing nothing.
    The versions compared are those of the last run that WROTE chunks."""
    c, base = await based(engines, settings)
    await rebaseline(c, base, rebaseline=False, now=T0 + timedelta(hours=1))  # noop under p2
    res = await rebaseline(c, reread(base, 20))
    assert res.outcome == "ok"


async def test_a_rebaseline_of_a_halted_source_is_refused(engines: Any, settings: Settings) -> None:
    c, base = await based(engines, settings)
    await rebaseline(c, reread(base, 20), raw="other bytes", rebaseline=False)  # halts
    with pytest.raises(RebaselineRefused, match="rebaseline_source_halted"):
        await rebaseline(c, reread(base, 20), now=T0 + 2 * DAY)


async def test_a_rebaseline_of_a_source_with_no_document_is_refused(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    with pytest.raises(RebaselineRefused, match="rebaseline_no_document"):
        await rebaseline(c, [chunk(i) for i in range(3)])


async def test_a_rebaseline_that_recognises_no_old_chunk_still_halts(
    engines: Any, settings: Settings
) -> None:
    """The vanish halt stays: a chunker whose output matches nothing at all is a bug."""
    c, _ = await based(engines, settings)
    res = await rebaseline(c, [chunk(100 + i) for i in range(5)])
    assert res.outcome == "halted" and "every one of 30" in (res.halt_reason or "")
    assert await c.count() == 30


async def test_a_rebaseline_of_a_disabled_source_is_refused(
    engines: Any, settings: Settings
) -> None:
    """A disabled source serves nothing; re-reading it would bring its chunks back live."""
    c, base = await based(engines, settings)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE sources_registry SET status = 'disabled' WHERE source_id = :s"),
            {"s": c.source},
        )
    with pytest.raises(RebaselineRefused, match="rebaseline_source_disabled"):
        await rebaseline(c, reread(base, 20))


async def test_a_quarantined_leftover_is_superseded_by_the_live_chunk_of_its_slot(
    engines: Any, settings: Settings
) -> None:
    """Dev, 2026-12-08: 25 Chubb #retry1 rows quarantined by a crawl stayed quarantined for good after
    the s1 re-baseline made new text live at their slots: their text is in no reading any more, so no
    retry can take them up, and the ops view's quarantined count grows with every parser change until it
    stops being read. When a slot's live chunk is from this reading, a quarantined row at that slot that
    this reading does not make is superseded by it (retired, `superseded_by`; nothing deleted)."""
    c, base = await based(engines, settings, n=10)
    bad = chunk(3, "rule 3 new", is_quarantined=True, quarantine_reason="enrichment_failed: x")
    res, _ = await c.run([*base[:3], bad, *base[4:]], T0 + DAY, raw="v2")
    assert (res.outcome, res.retired) == ("ok", 0)  # the predecessor stays live, stale
    res, run = await c.run(reread(base, 4), T0 + 2 * DAY, raw="v2", version="p2", rebaseline=True)
    assert (res.outcome, res.inserted, res.retired) == ("ok", 4, 4)
    left = await c.rows(
        "SELECT q.state, q.superseded_by = l.chunk_id, q.quarantine_reason FROM chunk_ledger q"
        " JOIN chunk_ledger l ON l.source_id = q.source_id AND l.slot_key = q.slot_key"
        " AND l.state = 'live' WHERE q.source_id = :s AND q.chunk_hash = :h",
        h=bad.chunk_hash,
    )
    assert left == [("retired", True, "enrichment_failed: x")]
    assert await c.count("state = 'quarantined'") == 0
    # recorded, apart: the guard counts the 4 that were live; the run's record also keeps the leftover
    counts = "SELECT chunks_inserted, chunks_retired, leftovers_superseded FROM ingestion_runs"
    assert await c.rows(f"{counts} WHERE run_id = :r", r=run) == [(4, 4, 1)]


async def test_a_quarantined_chunk_this_reading_still_makes_is_never_superseded(
    engines: Any, settings: Settings
) -> None:
    """The quarantined replacement waiting for its retry is the reading's own text: it stays, and its
    stale predecessor stays live (invariants 3 and 6)."""
    c, base = await based(engines, settings, n=10)
    bad = chunk(3, "rule 3 new", is_quarantined=True, quarantine_reason="enrichment_failed: x")
    await c.run([*base[:3], bad, *base[4:]], T0 + DAY, raw="v2")
    res, _ = await c.run([*base[:3], bad, *base[4:]], T0 + 2 * DAY, raw="v2", version="p2",
                         rebaseline=True)  # fmt: skip
    assert res.outcome == "ok"
    assert await c.count("state = 'quarantined'") == 1
    assert await c.rows(
        "SELECT is_stale FROM chunk_ledger WHERE source_id = :s AND state = 'live' AND slot_key = 'slot-3'"
    ) == [(True,)]


async def _approve(engines: Any, halted_id: Any) -> Any:
    """A person approves the halt: the review row and the release run, as core.release does."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await release_repo.touch_review(s, halted_id, "reviewer-test", "approved")
        halted = await release_repo.fetch_halted_run(s, halted_id)
        assert halted is not None
        return await release_repo.insert_release_run(s, halted, halted_id)


async def vanish_halted(
    engines: Any, settings: Settings
) -> tuple[Crawler, list[IncomingChunk], Any]:
    """30 live chunks, then a re-baseline whose every chunk reads differently: the vanish halt."""
    c, _ = await based(engines, settings)
    renamed = [chunk(100 + i) for i in range(5)]
    res, halted_id = await c.run(renamed, T0 + DAY, raw=RAW, version="p2", rebaseline=True)
    assert res.outcome == "halted" and "every one of 30" in (res.halt_reason or "")
    return c, renamed, halted_id


async def test_a_vanish_halted_rebaseline_released_by_a_person_applies_as_a_rebaseline(
    engines: Any, settings: Settings
) -> None:
    """ADR 0040 addendum (parser plan D10): the release re-derives as a re-baseline. The new chunks go
    live, every old one is only recorded absent (never retired in this run), the source is active."""
    c, renamed, halted_id = await vanish_halted(engines, settings)
    release_id = await _approve(engines, halted_id)
    res, _ = await c.run(renamed, T0 + 2 * DAY, raw=RAW, version="p2", rebaseline=True,
                         run_id=release_id, release_of=halted_id)  # fmt: skip
    assert (res.outcome, res.inserted, res.retired) == ("ok", 5, 0)
    assert await c.count("state = 'live'") == 35
    assert await c.count("state = 'live' AND pending_retire_count > 0") == 30
    (src,) = await c.rows("SELECT status FROM sources_registry WHERE source_id = :s")
    assert src.status == "active"


async def test_a_released_rebaseline_that_differs_from_what_was_reviewed_stores_nothing(
    engines: Any, settings: Settings
) -> None:
    c, _, halted_id = await vanish_halted(engines, settings)
    release_id = await _approve(engines, halted_id)
    other = [chunk(200 + i) for i in range(6)]  # not the 5 chunks the reviewer saw
    res, _ = await c.run(other, T0 + 2 * DAY, raw=RAW, version="p2", rebaseline=True,
                         run_id=release_id, release_of=halted_id)  # fmt: skip
    assert res.outcome == "halted" and res.halt_reason == "release_drift"
    assert await c.count("state = 'live'") == 30 and await c.count() == 30
