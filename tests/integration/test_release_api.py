"""POST /v1/jobs/{run_id}/release: a person releases a halted run (invariant 3, Phase G2c).

Every halt here is a REAL halt (real parser stand-in, real delta engine, real Postgres). Documents are
synthetic rows ("Row 7"). The failure paths come first: what is refused, and that a refusal stores nothing.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest
from core.models.runs import Queue, ScopeError
from tests.factories import make_chunk
from tests.g2c_release_helpers import (
    REVIEWER,
    Api,
    Halted,
    edited_document,
    halt_a_source,
    later,
    make_api,
    one,
    q,
    read_pdf_from,
    x,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def docs(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, Any]:
    return read_pdf_from(monkeypatch)


@pytest_asyncio.fixture
async def h(engines: Any, settings: Settings, docs: dict[bytes, Any]) -> Halted:
    return await halt_a_source(engines, settings, docs)


@pytest_asyncio.fixture
async def api(settings: Settings, h: Halted) -> AsyncIterator[Api]:
    a = make_api(settings, h.store)
    yield a
    await a.aclose()


def ok(code: int) -> bool:
    return 200 <= code < 300


async def nothing_stored(h: Halted, api: Api) -> None:
    """A refused decision leaves no trace: no release run, no review, no audit row, no job queued."""
    assert await h.release_runs() == [] and api.enqueued.calls == []
    row = await h.run_row()
    assert (row.outcome, row.review_decision, row.reviewed_by, row.reviewed_at) == (
        "halted", None, None, None,
    )  # fmt: skip
    assert await h.audit() == [] and await h.status() == "halted"
    assert len(h.store.puts) == 2  # v1 and v2 from the setup; nothing since


# ---- who may decide -------------------------------------------------------------------------------


async def test_a_service_token_cannot_release_a_run(h: Halted, api: Api) -> None:
    res = await api.decide(h.run, headers=api.service())
    assert res.status_code == 403
    await nothing_stored(h, api)


async def test_no_token_is_401_and_a_garbage_run_id_is_not_a_server_error(
    h: Halted, api: Api
) -> None:
    r = await api.http.post(f"/v1/jobs/{h.run}/release", json={"decision": "approve", "note": "x"})
    assert r.status_code == 401
    assert (await api.decide("not-a-uuid")).status_code in (404, 422)


async def test_an_unknown_run_is_404(h: Halted, api: Api) -> None:
    assert (await api.decide(uuid4())).status_code == 404
    assert api.enqueued.calls == []


@pytest.mark.parametrize(
    "body",
    [{"decision": "maybe", "note": "n"}, {"note": "n"}, {"decision": "approve"}],
)
async def test_a_malformed_decision_is_422_and_stores_nothing(
    h: Halted, api: Api, body: dict[str, Any]
) -> None:
    res = await api.http.post(f"/v1/jobs/{h.run}/release", json=body, headers=api.reviewer())
    assert res.status_code == 422
    await nothing_stored(h, api)


# ---- only a halted, undecided run can be decided ----------------------------------------------------


async def test_a_run_that_did_not_halt_cannot_be_decided(h: Halted, api: Api) -> None:
    other = (await q(h.engines, "SELECT run_id FROM ingestion_runs WHERE source_id = :s"
                     " AND outcome = 'ok'", s=h.source))[0][0]  # fmt: skip
    for decision in ("approve", "reject"):
        assert (await api.decide(other, decision)).status_code == 409
    assert await h.release_runs() == [] and api.enqueued.calls == []
    assert (await h.run_row(other)).review_decision is None


async def test_a_release_run_cannot_itself_be_released(h: Halted, api: Api) -> None:
    release = (await api.decide(h.run)).json()["release_run_id"]
    # the release run halts for some reason of its own; the database does not stop a review of it
    await x(h.engines, "UPDATE ingestion_runs SET outcome = 'halted' WHERE run_id = :r", r=release)
    for decision in ("approve", "reject"):
        assert (await api.decide(release, decision)).status_code == 409
    assert (await h.run_row(release)).review_decision is None
    assert await q(h.engines, "SELECT 1 FROM ingestion_runs WHERE release_of = :r", r=release) == []


async def test_a_second_approve_is_409_and_exactly_one_release_run_exists(
    h: Halted, api: Api
) -> None:
    first = await api.decide(h.run)
    assert first.status_code == 202
    assert (await api.decide(h.run)).status_code == 409
    assert (await api.decide(h.run, "reject")).status_code == 409
    assert len(await h.release_runs()) == 1 and len(api.enqueued.calls) == 1
    assert (await h.run_row()).review_decision == "approved"


async def test_two_approvals_at_once_make_one_release_run(h: Halted, api: Api) -> None:
    a, b = await asyncio.gather(api.decide(h.run), api.decide(h.run))
    assert sorted([a.status_code, b.status_code]) == [202, 409]
    assert len(await h.release_runs()) == 1 and len(api.enqueued.calls) == 1


async def test_a_rejected_run_cannot_be_approved_afterwards(h: Halted, api: Api) -> None:
    assert ok((await api.decide(h.run, "reject")).status_code)
    assert (await api.decide(h.run)).status_code == 409
    assert await h.release_runs() == [] and api.enqueued.calls == []


# ---- approve is refused when the world moved, and stores nothing -----------------------------------


@pytest.mark.parametrize("key", ["replaced", "absent", "to_embed", "to_touch"])
async def test_approve_with_drifted_counts_is_409_and_stores_nothing(
    h: Halted, api: Api, key: str
) -> None:
    await x(h.engines, "UPDATE ingestion_runs SET proposed_diff = jsonb_set(proposed_diff,"
            " ARRAY[:k], to_jsonb((proposed_diff ->> :k)::int + 1)) WHERE run_id = :r",
            k=key, r=h.run)  # fmt: skip
    res = await api.decide(h.run)
    assert res.status_code == 409
    await nothing_stored(h, api)


async def test_approve_when_the_ledger_changed_since_the_halt_is_409(h: Halted, api: Api) -> None:
    """Counts are re-derived against the ledger as it is NOW, not as it was at the halt."""
    async with plain_session(h.engines[DbRole.SERVICE]) as s:  # a live chunk the halt never saw
        doc = (await s.execute(text("SELECT document_id FROM documents WHERE source_id = :s"
                                    " LIMIT 1"), {"s": h.source})).scalar_one()  # fmt: skip
        await make_chunk(s, h.tenant, h.source, doc, slot_key="slot-added-later")
    assert (await api.decide(h.run)).status_code == 409
    await nothing_stored(h, api)


@pytest.mark.parametrize("column", ["parser_version", "normaliser_version"])
async def test_approve_after_a_parser_or_normaliser_change_is_409(
    h: Halted, api: Api, column: str
) -> None:
    await x(h.engines, f"UPDATE ingestion_runs SET {column} = 'older/0+c0' WHERE run_id = :r",
            r=h.run)  # fmt: skip
    assert (await api.decide(h.run)).status_code == 409
    await nothing_stored(h, api)


async def test_approve_with_the_stored_bytes_gone_is_410_and_nothing_is_fetched_or_written(
    h: Halted, api: Api
) -> None:
    key = (await h.run_row()).source_object_key
    del h.store.objects[(h.tenant, key)]
    puts_before = list(h.store.puts)
    assert (await api.decide(h.run)).status_code == 410
    await nothing_stored(h, api)
    assert h.store.puts == puts_before  # the object store is never written
    assert ok((await api.decide(h.run, "reject")).status_code)  # a halted run can still be closed


# ---- reject ------------------------------------------------------------------------------------


async def test_reject_stores_nothing_reactivates_the_source_and_is_audited(
    h: Halted, api: Api
) -> None:
    before = await h.chunks()
    res = await api.decide(h.run, "reject", note="garbled parse, not a real change")
    assert ok(res.status_code)
    assert await h.chunks() == before  # not one chunk touched
    assert await h.release_runs() == [] and api.enqueued.calls == []
    row = await h.run_row()
    assert (row.outcome, row.review_decision, row.reviewed_by) == ("halted", "rejected", REVIEWER)
    assert row.reviewed_at is not None and await h.status() == "active"
    ((actor, action, detail),) = await h.audit()
    assert (actor, action) == (REVIEWER, "ingest.release.rejected")
    assert "garbled parse, not a real change" in str(detail) and str(h.run) in str(detail)


async def test_after_a_reject_the_same_bytes_halt_again_on_the_next_crawl(
    h: Halted, api: Api
) -> None:
    from tests.ingest_helpers import start_run

    assert ok((await api.decide(h.run, "reject")).status_code)
    again = await start_run(
        h.engines, h.store, tenant=h.tenant, queue=h.queue, source=h.source, data=b"v2"
    )
    res = await run_ingest(h.deps, again)
    assert res.outcome == "halted" and "would be retired or replaced" in (res.halt_reason or "")
    assert await h.status() == "halted"  # a fresh halt, not "pending review" on the old one


# ---- approve, end to end --------------------------------------------------------------------------


async def test_approve_creates_one_release_run_on_the_same_queue_and_changes_nothing_yet(
    h: Halted, api: Api
) -> None:
    before = await h.chunks()
    res = await api.decide(h.run, note="reviewed against the source")
    assert res.status_code == 202
    release = res.json()["release_run_id"]
    assert api.enqueued.calls == [(UUID(release), Queue.GLOBAL)]
    r = await h.run_row(release)
    halted = await h.run_row()
    assert (r.mode, str(r.release_of), r.outcome) == ("release", str(h.run), "pending")
    assert (r.tenant_id, r.queue, r.source_id) == (halted.tenant_id, halted.queue, h.source)
    assert r.source_object_key == halted.source_object_key  # the SAME bytes, not a fresh fetch
    assert (halted.outcome, halted.review_decision, halted.reviewed_by) == (
        "halted", "approved", REVIEWER,
    )  # fmt: skip
    ((actor, action, detail),) = await h.audit()
    assert (actor, action) == (REVIEWER, "ingest.release.approved")
    assert "reviewed against the source" in str(detail)
    assert await h.chunks() == before  # approval alone writes no chunk
    assert len(h.store.puts) == 2  # v1 and v2, written by the setup and by nobody since


async def test_the_release_run_supersedes_and_matches_the_proposed_diff(
    h: Halted, api: Api
) -> None:
    release = UUID((await api.decide(h.run)).json()["release_run_id"])
    result = await run_ingest(h.deps, release)
    p = h.proposed
    assert result.outcome == "ok"
    assert (result.inserted, result.retired) == (p["replaced"] + p["to_embed"], p["replaced"])
    assert result.touched == p["to_touch"]
    gen2 = await h.chunks("revision = 2")
    assert len(gen2) == p["replaced"] and all(c.state == "live" for c in gen2)
    old = await h.chunks("state = 'retired'")  # superseded, never deleted or overwritten
    assert len(old) == p["replaced"] and all(c.revision == 1 and c.superseded_by for c in old)
    assert {c.superseded_by for c in old} == {c.chunk_id for c in gen2}
    assert await h.status() == "active"
    assert (await h.run_row()).outcome == "halted"  # the halt stays on record
    assert (await h.run_row(release)).outcome == "ok"
    assert len(await h.release_runs()) == 1


async def test_the_release_run_reads_the_same_bytes_without_the_store_being_written(
    h: Halted, api: Api
) -> None:
    release = UUID((await api.decide(h.run)).json()["release_run_id"])
    puts, gets = list(h.store.puts), h.store.calls.count("get")
    await run_ingest(h.deps, release)
    assert h.store.puts == puts and h.store.calls.count("get") > gets


async def test_a_global_release_runs_only_under_the_global_queue_and_writes_global_chunks(
    h: Halted, api: Api, settings: Settings
) -> None:
    release = UUID((await api.decide(h.run)).json()["release_run_id"])
    r = await h.run_row(release)
    assert (r.tenant_id, r.queue) == ("GLOBAL", "global-ingest")
    from tests.ingest_helpers import deps

    wrong = deps(h.engines, settings, Queue.TENANT, h.store, h.gw)  # a tenant worker
    with pytest.raises(ScopeError):
        await run_ingest(wrong, release)
    assert (await h.run_row(release)).outcome == "pending" and await h.status() == "halted"
    await run_ingest(h.deps, release)
    assert {c.tenant_id for c in await h.chunks()} == {"GLOBAL"}


# ---- the engine's other rules still apply under release ----------------------------------------------


async def test_a_release_confirms_nothing_about_absences_they_still_need_two_crawls(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    from tests.ingest_helpers import start_run

    h = await halt_a_source(engines, settings, docs, second=edited_document(n_rows=25))
    assert h.proposed["absent"] > 0
    api = make_api(settings, h.store)
    try:
        release = UUID((await api.decide(h.run)).json()["release_run_id"])
        result = await run_ingest(h.deps, release)
        assert result.outcome == "ok" and result.retired == h.proposed["replaced"]
        live = await h.chunks("state = 'live'")
        assert len(live) == h.live_before  # nothing absent was retired by the release
        assert sum(1 for c in live if c.pending_retire_count == 1) == h.proposed["absent"]
        # a second, independent, spaced crawl of the same bytes is what retires them
        second = await start_run(
            engines, h.store, tenant=h.tenant, queue=h.queue, source=h.source, data=b"v2"
        )
        res = await run_ingest(h.deps, second, later(2))
        # 17 of 44 is over 30%: the confirming crawl is its own halt and needs its own release
        # (invariant 3; owner 2026-12-10). Nothing is retired until then.
        assert res.outcome == "halted" and res.retired == 0
        assert "confirming crawl" in (res.halt_reason or "")
    finally:
        await api.aclose()


async def test_a_quarantined_replacement_does_not_retire_its_predecessor_under_release(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    """A tenant email source: every replacement is carrier_to_agency, so quarantined until a human
    confirms it (invariants 3 and 19). The release lifts the halt and nothing else."""
    h = await halt_a_source(engines, settings, docs, scope="tenant")
    api = make_api(settings, h.store)
    try:
        res = await api.decide(h.run)
        assert res.status_code == 202
        assert [c[1] for c in api.enqueued.calls] == [Queue.TENANT]  # the halted run's queue
        release = UUID(res.json()["release_run_id"])
        result = await run_ingest(h.deps, release)
        assert result.outcome == "ok" and result.retired == 0
        assert len(await h.chunks("state = 'live'")) == h.live_before  # no predecessor retired
        quarantined = await h.chunks("state = 'quarantined'")
        assert len(quarantined) >= h.proposed["replaced"]
        assert (await one(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s"
                          " AND state = 'live' AND is_stale", s=h.source))[0] > 0  # fmt: skip
        assert await h.status() == "active"
    finally:
        await api.aclose()


async def test_a_tenant_halt_is_released_on_the_tenant_queue_never_the_global_one(
    engines: Any, settings: Settings, docs: dict[bytes, Any]
) -> None:
    h = await halt_a_source(engines, settings, docs, scope="tenant")
    api = make_api(settings, h.store)
    try:
        release = (await api.decide(h.run)).json()["release_run_id"]
        r = await h.run_row(release)
        assert (r.tenant_id, r.queue) == (h.tenant, "tenant-ingest")
        assert [c[1] for c in api.enqueued.calls] == [Queue.TENANT]
    finally:
        await api.aclose()
