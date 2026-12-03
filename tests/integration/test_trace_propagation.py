"""Phase A done-criterion: one trace id joins an API request, its run row and the LLM spend.

API (test-only route, no JWT yet) -> ingestion_runs row -> worker noop_job -> gateway -> llm_spend.
The gateway's HTTP side is a mock transport; the database and the app code are real.
"""

import httpx
import pytest
from fastapi import FastAPI, Request
from sqlalchemy import text

from api.main import create_app
from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories.runs import insert_run
from core.models.context import TenantContext
from core.models.ids import uuid7
from core.models.runs import Queue, ScopeError
from core.observability.trace import current_trace_id
from tests.factories import GLOBAL, make_tenant
from worker.jobs.noop import noop_job
from worker.resources import build_resources

pytestmark = pytest.mark.integration

TRACE = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


def mock_gateway(dim: int) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body = {
            "model": "m",
            "data": [{"embedding": [0.0] * dim}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 0},
        }
        return httpx.Response(200, json=body, headers={"x-litellm-response-cost": "0.001"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def app_with_run_route(
    settings: Settings, tenant_id: str, queue: Queue
) -> tuple[FastAPI, list[str]]:
    app = create_app(settings)
    run_ids: list[str] = []

    @app.post("/_test/runs")
    async def make_run(request: Request) -> dict[str, str | None]:  # test-only route
        run_id = uuid7()
        trace = current_trace_id()
        async with tenant_session(request.app.state.engine, TenantContext(tenant_id)) as s:
            await insert_run(
                s,
                run_id=run_id,
                tenant_id=tenant_id,
                queue=queue,
                trace_id=trace,
                source_object_key=f"runs/{run_id}",
            )  # type: ignore[arg-type]
        run_ids.append(str(run_id))
        return {"run_id": str(run_id), "trace_id": trace}

    return app, run_ids


async def test_one_trace_id_joins_request_run_and_spend(settings: Settings, seeded_db: str) -> None:
    from httpx import ASGITransport

    service = await _service(settings)
    async with plain_session(service) as s:
        tenant = await make_tenant(s)

    app, run_ids = app_with_run_route(settings, tenant, Queue.TENANT)
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        resp = await client.post("/_test/runs", headers={"X-Trace-Id": TRACE})
    assert resp.headers["X-Trace-Id"] == TRACE and resp.json()["trace_id"] == TRACE

    res = build_resources(settings, Queue.TENANT, mock_gateway(settings.embed_dim))
    try:
        assert await noop_job({"res": res}, run_ids[0]) == "noop"
    finally:
        await res.engine.dispose()
        await app.state.engine.dispose()

    async with plain_session(service) as s:
        joined = (
            await s.execute(
                text(
                    "SELECT r.outcome, r.tenant_id, sp.tenant_id, sp.task FROM ingestion_runs r "
                    "JOIN llm_spend sp ON sp.trace_id = r.trace_id WHERE r.trace_id = :t"
                ),
                {"t": TRACE},
            )
        ).all()
    await service.dispose()
    assert [tuple(r) for r in joined] == [("noop", tenant, tenant, "embed")]


async def test_a_job_on_the_wrong_queue_fails_closed(settings: Settings, seeded_db: str) -> None:
    service = await _service(settings)
    async with plain_session(service) as s:
        tenant = await make_tenant(s)
        run_id = uuid7()
        await insert_run(
            s,
            run_id=run_id,
            tenant_id=tenant,
            queue=Queue.TENANT,
            trace_id=uuid7(),
            source_object_key=f"runs/{run_id}",
        )
        gid = uuid7()
        await insert_run(
            s,
            run_id=gid,
            tenant_id=GLOBAL,
            queue=Queue.GLOBAL,
            trace_id=uuid7(),
            source_object_key=f"runs/{gid}",
        )
    res_g = build_resources(settings, Queue.GLOBAL, mock_gateway(settings.embed_dim))
    res_t = build_resources(settings, Queue.TENANT, mock_gateway(settings.embed_dim))
    try:
        with pytest.raises(ScopeError):
            await noop_job({"res": res_g}, str(run_id))  # tenant run on the global queue
        with pytest.raises(ScopeError):
            await noop_job({"res": res_t}, str(gid))  # global run on the tenant queue
        with pytest.raises(ScopeError):
            await noop_job({"res": res_t}, str(uuid7()))  # unknown run
    finally:
        await res_g.engine.dispose()
        await res_t.engine.dispose()
        await service.dispose()


async def _service(settings: Settings):  # type: ignore[no-untyped-def]
    from core.db import create_engine

    return create_engine(settings, DbRole.SERVICE)
