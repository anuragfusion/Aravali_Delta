"""POST /v1/ingest/global: service token only; stores the PDF under GLOBAL, inserts a pending run,
enqueues after the commit."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest
from core.models.runs import Queue
from tests.factories import make_carrier
from tests.g2d_helpers import GLOBAL, PDF, body, counts, q, svc, trigger_env
from tests.ingest_helpers import CountingClassifier, deps, table_document, unsalted

pytestmark = pytest.mark.integration
URL = "/v1/ingest/global"


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with trigger_env(settings, engines) as e:
        yield e


async def post(env: Any, **fields: Any) -> Any:
    pdf = fields.pop("pdf", PDF)
    return await env["http"].post(URL, json=body(pdf, **fields), headers=svc())


async def test_a_service_token_starts_a_global_run_and_enqueues_it_after_commit(env: Any) -> None:
    r = await post(env, source_id=str(env["source"]))
    assert r.status_code == 202
    j = r.json()
    assert set(j) == {"run_id", "source_id", "status"}
    assert j["status"] == "queued" and j["source_id"] == str(env["source"])
    (row,) = await q(
        env["engines"],
        "SELECT tenant_id, queue, outcome, mode, source_object_key, source_id FROM ingestion_runs"
        " WHERE run_id = :r",
        r=j["run_id"],
    )
    assert row[:4] == (GLOBAL, "global-ingest", "pending", "normal")
    assert row[4].startswith(f"corpus/{env['source']}/") and row[4].endswith(".pdf")
    assert str(row[5]) == str(env["source"])
    assert env["store"].objects == {(GLOBAL, row[4]): PDF}  # under GLOBAL, key made by the server
    (call,) = env["enqueue"].calls
    assert (str(call[0]), call[1]) == (j["run_id"], Queue.GLOBAL)
    assert env["enqueue"].seen == [[("pending",)]]  # the row was already committed and visible


async def test_a_second_call_on_a_busy_source_is_409_and_writes_nothing(env: Any) -> None:
    assert (await post(env, source_id=str(env["source"]))).status_code == 202
    before = await counts(env)
    r = await post(env, source_id=str(env["source"]), pdf=PDF + b" other")
    assert r.status_code == 409 and "source_busy" in r.text
    assert await counts(env) == before and len(env["enqueue"].calls) == 1


async def test_two_concurrent_calls_on_one_source_create_exactly_one_run(env: Any) -> None:
    rs = await asyncio.gather(
        post(env, source_id=str(env["source"])), post(env, source_id=str(env["source"]))
    )
    assert sorted(r.status_code for r in rs) == [202, 409]
    (n,) = await q(
        env["engines"],
        "SELECT count(*) FROM ingestion_runs WHERE source_id = :s",
        s=env["source"],
    )
    assert n[0] == 1 and len(env["store"].objects) == 1 and len(env["enqueue"].calls) == 1


async def test_an_oversized_pdf_is_413_and_nothing_is_stored(env: Any, settings: Settings) -> None:
    env["app"].state.settings = env["app"].state.settings.model_copy(update={"max_pdf_bytes": 10})
    before = await counts(env)
    assert (await post(env, source_id=str(env["source"]))).status_code == 413
    assert await counts(env) == before and env["enqueue"].calls == []


async def test_bytes_without_the_pdf_magic_are_422_and_nothing_is_stored(env: Any) -> None:
    before = await counts(env)
    r = await post(env, source_id=str(env["source"]), pdf=b"<html>not a pdf</html>")
    assert r.status_code == 422
    assert await counts(env) == before and env["enqueue"].calls == []


async def test_a_pdf_over_the_page_cap_is_422_and_nothing_is_stored(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table_document()[0])
    env["app"].state.settings = env["app"].state.settings.model_copy(update={"max_pdf_pages": 0})
    before = await counts(env)
    assert (await post(env, source_id=str(env["source"]))).status_code == 422
    assert await counts(env) == before and env["enqueue"].calls == []


async def test_an_unknown_source_id_is_404_and_nothing_is_stored(env: Any) -> None:
    before = await counts(env)
    r = await post(env, source_id="018f0000-0000-7000-8000-000000000000")
    assert r.status_code == 404 and "source" in r.text.lower()  # not the router's bare Not Found
    assert await counts(env) == before and env["enqueue"].calls == []


async def test_a_body_that_names_a_tenant_is_rejected_and_writes_nothing(env: Any) -> None:
    before = await counts(env)
    r = await post(env, source_id=str(env["source"]), tenant_id="agy_someone")
    assert r.status_code == 422
    assert await counts(env) == before and env["enqueue"].calls == []


async def test_a_caller_cannot_choose_the_object_key(env: Any) -> None:
    before = await counts(env)
    r = await post(env, source_id=str(env["source"]), object_key="uploads/x.pdf")
    assert r.status_code == 422 and await counts(env) == before


async def test_a_new_url_and_carrier_registers_a_global_carrier_site_source(env: Any) -> None:
    url = "https://carrier-a.example.invalid/guide.pdf"
    r = await post(env, url=url, carrier_id=str(env["carrier"]))
    assert r.status_code == 202
    (src,) = await q(
        env["engines"],
        "SELECT tenant_id, source_type, carrier_id FROM sources_registry WHERE source_id = :s",
        s=r.json()["source_id"],
    )
    assert src[:2] == (GLOBAL, "carrier_site") and src[2] == env["carrier"]


async def test_an_unknown_carrier_is_refused_and_nothing_is_stored(env: Any) -> None:
    before = await counts(env)
    r = await post(
        env,
        url="https://carrier-a.example.invalid/g.pdf",
        carrier_id="018f0000-0000-7000-8000-000000000000",
    )
    assert r.status_code in (404, 422) and "carrier" in r.text.lower()
    assert await counts(env) == before and env["enqueue"].calls == []


async def test_a_failed_enqueue_is_503_marks_the_run_error_and_frees_the_source(env: Any) -> None:
    env["enqueue"].fail = True
    r = await post(env, source_id=str(env["source"]))
    assert r.status_code == 503
    ((outcome, reason),) = await q(
        env["engines"],
        "SELECT outcome, halt_reason FROM ingestion_runs WHERE source_id = :s",
        s=env["source"],
    )
    assert (outcome, reason) == ("error", "enqueue_failed")
    env["enqueue"].fail = False
    assert (await post(env, source_id=str(env["source"]))).status_code == 202  # not busy
    (n,) = await q(
        env["engines"],
        "SELECT count(*) FROM ingestion_runs WHERE source_id = :s",
        s=env["source"],
    )
    assert n[0] == 2


async def test_a_run_made_by_the_endpoint_runs_to_ok(
    env: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = {PDF: table_document()}
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table[unsalted(data)])
    r = await post(env, source_id=str(env["source"]))
    assert r.status_code == 202
    d = deps(env["engines"], settings, Queue.GLOBAL, env["store"], CountingClassifier())
    result = await run_ingest(d, r.json()["run_id"])
    assert result.outcome == "ok" and result.inserted > 0
    (row,) = await q(
        env["engines"], "SELECT outcome FROM ingestion_runs WHERE run_id = :r", r=r.json()["run_id"]
    )
    assert row[0] == "ok"


async def test_a_url_already_registered_to_another_carrier_is_409(env: Any) -> None:
    url = f"https://carrier-a.example.invalid/{uuid4().hex}.pdf"
    assert (await post(env, url=url, carrier_id=str(env["carrier"]))).status_code == 202
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        other = await make_carrier(s)
    before, calls = await counts(env), len(env["enqueue"].calls)
    r = await post(env, url=url, carrier_id=str(other))
    assert r.status_code == 409 and r.json()["code"] == "carrier_mismatch"
    assert await counts(env) == before and len(env["enqueue"].calls) == calls
    same = await post(env, url=url, carrier_id=str(env["carrier"]))  # same carrier: as before
    assert same.json()["code"] == "source_busy"  # the first run is still open
