"""GET /v1/jobs and GET /v1/jobs/{run_id}: crawl health, service token only. A HALTED run also
returns the diff the engine would have applied, re-derived by re-reading the run's stored bytes with
the same parser and engine; read-only, never a fresh fetch, never a write to the object store."""

from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio

from core.config.settings import Settings
from core.ingest import run_ingest
from core.models.runs import Queue
from tests.g2c_read_helpers import (
    global_source,
    long_table_document,
    patch_reader,
    q,
    read_env,
    svc,
)  # fmt: skip
from tests.ingest_helpers import CountingClassifier, deps, start_run, table_document

pytestmark = pytest.mark.integration
ITEM_KEYS = {
    "run_id", "tenant_id", "source_id", "queue", "outcome", "halt_reason", "proposed_diff",
    "parser_version", "created_at", "finished_at", "reviewed_by", "review_decision",
}  # fmt: skip
SAMPLE = 20


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    async with read_env(settings, engines) as e:
        e["docs"] = patch_reader(monkeypatch)
        yield e


async def halted(env: Any, v1: Any, v2: Any) -> tuple[Any, Any]:
    """Ingest v1 (live chunks), then v2, which would retire most of them: the engine halts."""
    env["docs"][b"v1"], env["docs"][b"v2"] = v1, v2
    tenant, source = await global_source(env["engines"])
    d = deps(env["engines"], env["settings"], Queue.GLOBAL, env["store"], CountingClassifier())
    first = await start_run(
        env["engines"], env["store"], tenant=tenant, queue=Queue.GLOBAL, source=source
    )
    assert (await run_ingest(d, first)).outcome == "ok"
    run = await start_run(
        env["engines"], env["store"], tenant=tenant, queue=Queue.GLOBAL, source=source, data=b"v2"
    )
    assert (await run_ingest(d, run)).outcome == "halted"
    return run, source


async def get_job(env: Any, run: Any) -> Any:
    return await env["http"].get(f"/v1/jobs/{run}", headers=svc())


async def test_a_halted_run_returns_its_row_and_a_diff_that_matches_proposed_diff(
    env: Any,
) -> None:
    run, source = await halted(env, table_document(), table_document(10))
    r = await get_job(env, run)
    assert r.status_code == 200, r.text
    j = r.json()
    assert ITEM_KEYS <= set(j) and j["run_id"] == str(run) and j["source_id"] == str(source)
    assert (j["outcome"], j["tenant_id"], j["reviewed_by"], j["review_decision"]) == (
        "halted", "GLOBAL", None, None,
    )  # fmt: skip
    assert j["halt_reason"] and j["proposed_diff"]
    diff = j["diff"]
    assert {"retired", "added", "replaced", "counts", "sample_limit"} <= set(diff)
    assert diff["counts"] == j["proposed_diff"]  # re-derived, and it agrees with what was recorded
    assert diff["sample_limit"] == SAMPLE
    assert j["proposed_diff"]["absent"] > SAMPLE and len(diff["retired"]) == SAMPLE
    for side in ("retired", "added"):
        assert len(diff[side]) <= SAMPLE
        for c in diff[side]:
            assert {"stable_path", "display_path", "text_preview"} <= set(c)
    for pair in diff["replaced"]:
        assert {"old", "new"} == set(pair) and len(diff["replaced"]) <= SAMPLE
    assert all("chunk_id" in c for c in diff["retired"])  # a retired chunk is identifiable


async def test_the_diff_cannot_leak_more_than_200_characters_of_chunk_text(env: Any) -> None:
    run, source = await halted(env, long_table_document(30), long_table_document(5))
    (longest,) = await q(
        env["engines"],
        "SELECT max(length(text)) FROM chunk_ledger WHERE source_id = :s",
        s=source,
    )
    assert longest[0] > 300, "precondition: the fixture really has chunks longer than the cap"
    diff = (await get_job(env, run)).json()["diff"]
    previews = [c["text_preview"] for c in diff["retired"] + diff["added"]]
    previews += [p[s]["text_preview"] for p in diff["replaced"] for s in ("old", "new")]
    assert previews and max(len(p) for p in previews) <= 200
    assert max(len(p) for p in previews) >= 100  # truncated, not blanked


async def test_getting_a_job_changes_nothing(env: Any) -> None:
    run, source = await halted(env, table_document(), table_document(10))
    sql = "SELECT count(*), count(*) FILTER (WHERE state = 'live') FROM chunk_ledger WHERE source_id = :s"
    runs = "SELECT run_id, outcome FROM ingestion_runs WHERE source_id = :s ORDER BY created_at"
    before = (await q(env["engines"], sql, s=source), await q(env["engines"], runs, s=source))
    objects = dict(env["store"].objects)
    assert (await get_job(env, run)).status_code == 200
    assert (await get_job(env, run)).status_code == 200
    assert (
        await q(env["engines"], sql, s=source),
        await q(env["engines"], runs, s=source),
    ) == before
    assert env["store"].objects == objects  # the store was read, not written


async def test_a_run_whose_bytes_are_gone_is_410_with_no_fetch_and_no_write(env: Any) -> None:
    run, source = await halted(env, table_document(), table_document(10))
    env["store"].objects.clear()  # lifecycle expiry, or an offboarding purge
    r = await get_job(env, run)
    assert r.status_code == 410, r.text
    assert env["store"].objects == {}  # nothing was written back
    # the run row is still there to read in the list, without a diff
    lst = await env["http"].get("/v1/jobs", params={"source_id": str(source)}, headers=svc())
    assert lst.status_code == 200 and str(run) in [i["run_id"] for i in lst.json()["items"]]


async def test_a_run_that_was_not_halted_has_no_diff(env: Any) -> None:
    env["docs"][b"v1"] = table_document(5)
    tenant, source = await global_source(env["engines"])
    d = deps(env["engines"], env["settings"], Queue.GLOBAL, env["store"], CountingClassifier())
    run = await start_run(
        env["engines"], env["store"], tenant=tenant, queue=Queue.GLOBAL, source=source
    )
    assert (await run_ingest(d, run)).outcome == "ok"
    env["store"].calls.clear()
    j = (await get_job(env, run)).json()
    assert j["outcome"] == "ok" and j.get("diff") is None
    assert env["store"].calls == []  # nothing to re-derive, so nothing was read


async def test_an_unknown_run_is_404_and_a_malformed_id_is_422(env: Any) -> None:
    assert (await get_job(env, uuid4())).status_code == 404
    assert (await get_job(env, "not-a-uuid")).status_code == 422


async def test_the_list_filters_by_outcome_and_source_and_pages_by_keyset(env: Any) -> None:
    run, source = await halted(env, table_document(), table_document(10))
    http = env["http"]
    both = await http.get("/v1/jobs", params={"source_id": str(source)}, headers=svc())
    assert both.status_code == 200
    got = both.json()["items"]
    assert [i["outcome"] for i in got].count("halted") == 1 and len(got) == 2
    assert all(set(i) == ITEM_KEYS for i in got)  # the list carries no diff
    only = await http.get(
        "/v1/jobs", params={"source_id": str(source), "outcome": "halted"}, headers=svc()
    )
    assert [i["run_id"] for i in only.json()["items"]] == [str(run)]
    ok = await http.get(
        "/v1/jobs", params={"source_id": str(source), "outcome": "ok"}, headers=svc()
    )
    assert str(run) not in [i["run_id"] for i in ok.json()["items"]]
    p1 = (
        await http.get("/v1/jobs", params={"source_id": str(source), "limit": 1}, headers=svc())
    ).json()
    assert len(p1["items"]) == 1 and p1["next_cursor"]
    p2 = (
        await http.get(
            "/v1/jobs",
            params={"source_id": str(source), "limit": 1, "cursor": p1["next_cursor"]},
            headers=svc(),
        )
    ).json()
    assert len(p2["items"]) == 1 and p2["next_cursor"] is None
    assert [i["run_id"] for i in p1["items"] + p2["items"]] == [i["run_id"] for i in got]
    bad = await http.get("/v1/jobs", params={"limit": 201}, headers=svc())
    assert bad.status_code in (400, 422)
