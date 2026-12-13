"""Release guards (Phase G2c review): the release applies exactly what the reviewer saw, only a live
halt can be decided, and a failed release can be decided again. Real halts, real engine, real Postgres."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio

from core.config.settings import Settings
from core.ingest import run_ingest
from tests.g2c_release_helpers import (
    Api,
    Halted,
    halt_a_source,
    make_api,
    q,
    read_pdf_from,
    seed_run,
    x,
)
from tests.ingest_helpers import start_run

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


async def approved_release(h: Halted, api: Api) -> UUID:
    res = await api.decide(h.run)
    assert res.status_code == 202
    return UUID(res.json()["release_run_id"])


async def stored_nothing(h: Halted, release: UUID, reason: str) -> None:
    row = await h.run_row(release)
    assert (row.outcome, row.proposed_diff) == ("halted", row.proposed_diff)
    assert (await q(h.engines, "SELECT halt_reason FROM ingestion_runs WHERE run_id = :r",
                    r=release))[0][0] == reason  # fmt: skip
    assert await h.status() == "halted"
    assert len(await h.chunks()) == h.live_before  # not one chunk written
    assert (await q(h.engines, "SELECT count(*) FROM documents WHERE source_id = :s",
                    s=h.source))[0][0] == 1  # fmt: skip


# ---- the release applies exactly the diff the reviewer saw -------------------------------------------


async def test_a_release_run_whose_diff_differs_from_the_approved_one_stores_nothing(
    h: Halted, api: Api
) -> None:
    release = await approved_release(h, api)
    await x(h.engines, "UPDATE ingestion_runs SET proposed_diff = jsonb_set(proposed_diff,"
            " ARRAY['replaced'], to_jsonb((proposed_diff ->> 'replaced')::int + 1))"
            " WHERE run_id = :r", r=h.run)  # fmt: skip
    result = await run_ingest(h.deps, release)
    assert result.outcome == "halted" and result.halt_reason == "release_drift"
    await stored_nothing(h, release, "release_drift")


async def test_a_release_run_whose_parser_version_differs_stores_nothing(
    h: Halted, api: Api
) -> None:
    release = await approved_release(h, api)
    await x(h.engines, "UPDATE ingestion_runs SET parser_version = 'older/0+c0' WHERE run_id = :r",
            r=h.run)  # fmt: skip
    result = await run_ingest(h.deps, release)
    assert result.outcome == "halted" and result.halt_reason == "release_drift"
    await stored_nothing(h, release, "release_drift")


async def test_a_release_run_whose_reader_version_differs_stores_nothing(
    h: Halted, api: Api
) -> None:
    """ADR 0052: the reviewer saw rows read under one reader version; the worker now has another."""
    release = await approved_release(h, api)
    await x(h.engines, "UPDATE ingestion_runs SET reader_version = 'r-older',"
            " reader_counts = '{}'::jsonb WHERE run_id = :r", r=h.run)  # fmt: skip
    result = await run_ingest(h.deps, release)
    assert result.outcome == "halted" and result.halt_reason == "release_drift"
    await stored_nothing(h, release, "release_drift")


async def test_a_release_run_whose_diff_matches_the_approved_one_is_applied(
    h: Halted, api: Api
) -> None:
    release = await approved_release(h, api)
    assert (await run_ingest(h.deps, release)).outcome == "ok"
    assert await h.status() == "active"


# ---- only a live halt can be decided ---------------------------------------------------------------


async def test_a_stub_halted_run_is_not_decidable_and_reject_never_unhalts_the_source(
    h: Halted, api: Api
) -> None:
    again = await start_run(
        h.engines, h.store, tenant=h.tenant, queue=h.queue, source=h.source, data=b"v2"
    )
    res = await run_ingest(h.deps, again)  # the source is halted: a stub, no proposed diff
    assert res.outcome == "halted" and "pending review" in (res.halt_reason or "")
    for decision in ("reject", "approve"):
        assert (await api.decide(again, decision)).status_code == 409
    assert (await h.run_row(again)).review_decision is None
    assert await h.status() == "halted" and api.enqueued.calls == []


async def test_a_run_for_a_source_that_is_no_longer_halted_is_not_decidable(
    h: Halted, api: Api
) -> None:
    await x(h.engines, "UPDATE sources_registry SET status = 'active' WHERE source_id = :s",
            s=h.source)  # fmt: skip
    for decision in ("reject", "approve"):
        assert (await api.decide(h.run, decision)).status_code == 409
    assert (await h.run_row()).review_decision is None
    assert await h.release_runs() == [] and api.enqueued.calls == []


async def test_an_older_halted_run_is_not_decidable_once_a_newer_one_exists(
    h: Halted, api: Api
) -> None:
    newer = await seed_run(h.engines, h.tenant)
    await x(h.engines, "UPDATE ingestion_runs SET source_id = :s, proposed_diff = '{\"absent\": 1}'"
            " WHERE run_id = :r", s=h.source, r=newer)  # fmt: skip
    assert (await api.decide(h.run, "reject")).status_code == 409
    assert await h.status() == "halted" and (await h.run_row()).review_decision is None


# ---- a failed release can be decided again ----------------------------------------------------------


async def test_a_failed_release_run_can_be_decided_again(h: Halted, api: Api) -> None:
    release = await approved_release(h, api)
    key = (await h.run_row()).source_object_key
    data = h.store.objects.pop((h.tenant, key))  # the bytes are gone: the release run errors
    with pytest.raises(Exception):  # noqa: B017, PT011 - the store's own miss, re-raised to the queue
        await run_ingest(h.deps, release)
    assert (await h.run_row(release)).outcome == "error"
    h.store.objects[(h.tenant, key)] = data
    again = await api.decide(h.run)
    assert again.status_code == 202  # the unique index allows one release per halted run:
    assert UUID(again.json()["release_run_id"]) == release  # so the failed one is revived
    assert (await h.run_row(release)).outcome == "pending" and len(await h.release_runs()) == 1
    assert [c[0] for c in api.enqueued.calls] == [release, release]
    assert (await run_ingest(h.deps, release)).outcome == "ok"
    assert await h.status() == "active"
