"""The reviewer path through the real API and Postgres."""

from typing import Any

import httpx
import pytest
import pytest_asyncio

from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.factories import make_chunk, make_document, make_source, make_tenant
from tests.fakes import FakeLitellm, make_app, token_for

pytestmark = pytest.mark.integration
PENDING = {"state": "quarantined", "quarantine_reason": "awaiting_human_confirmation"}


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        src = await make_source(s, tenant)
        chunk = await make_chunk(s, tenant, src, await make_document(s, tenant, src), **PENDING)
    app = make_app(settings, FakeLitellm())
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    yield {"http": http, "tenant": tenant, "chunk": chunk, "settings": settings}
    await http.aclose()
    await app.state.engine.dispose()


def hdr(env: Any, **claims: Any) -> dict[str, str]:
    claims = {"sub": "alex@agency.test", "role": "reviewer"} | claims
    return {"Authorization": "Bearer " + token_for(env["settings"], env["tenant"], **claims)}


async def test_a_reviewer_sees_the_queue_and_confirms(env: Any) -> None:
    http = env["http"]
    queue = (await http.get("/v1/review/chunks", headers=hdr(env))).json()
    assert [i["id"] for i in queue] == [str(env["chunk"])] and queue[0]["text"] == "test chunk"
    assert (
        await http.post(f"/v1/review/chunks/{env['chunk']}/confirm", headers=hdr(env))
    ).status_code == 204
    assert (await http.get("/v1/review/chunks", headers=hdr(env))).json() == []


async def test_the_reviewer_name_in_the_audit_log_comes_from_the_token(
    env: Any, engines: Any
) -> None:
    await env["http"].post(f"/v1/review/chunks/{env['chunk']}/confirm", headers=hdr(env))
    async with plain_session(engines[DbRole.SERVICE]) as s:
        from sqlalchemy import text

        actor = await s.scalar(
            text("SELECT actor FROM audit_log WHERE tenant_id = :t"), {"t": env["tenant"]}
        )
    assert actor == "alex@agency.test"


async def test_reject_retires_the_chunk(env: Any) -> None:
    http = env["http"]
    assert (
        await http.post(f"/v1/review/chunks/{env['chunk']}/reject", headers=hdr(env))
    ).status_code == 204
    assert (
        await http.post(f"/v1/review/chunks/{env['chunk']}/confirm", headers=hdr(env))
    ).status_code == 409


@pytest.mark.parametrize(
    "claims", [{"role": "member"}, {"role": None}, {"sub": None}, {"sub": "  "}]
)
async def test_only_a_named_reviewer_may_review(env: Any, claims: dict[str, Any]) -> None:
    res = await env["http"].get("/v1/review/chunks", headers=hdr(env, **claims))
    assert res.status_code == 403


async def test_another_agencys_reviewer_cannot_touch_the_chunk(env: Any, engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        other = await make_tenant(s)
    h = {"Authorization": "Bearer " + token_for(env["settings"], other, sub="eve", role="reviewer")}
    assert (await env["http"].get("/v1/review/chunks", headers=h)).json() == []
    assert (
        await env["http"].post(f"/v1/review/chunks/{env['chunk']}/confirm", headers=h)
    ).status_code == 404


async def test_a_reviewer_name_in_the_body_is_refused(env: Any) -> None:
    res = await env["http"].post(
        f"/v1/review/chunks/{env['chunk']}/confirm",
        json={"tenant_id": "agy_other"},
        headers=hdr(env),
    )
    assert res.status_code == 403


async def test_no_token_is_401(env: Any) -> None:
    assert (await env["http"].get("/v1/review/chunks")).status_code == 401


async def test_the_staff_command_curates_an_edge_and_refuses_a_second_time(engines: Any) -> None:
    from argparse import Namespace
    from uuid import uuid4

    from sqlalchemy import text

    from core.models.ids import uuid7
    from ops.review_edges import _run

    a, b, e = uuid7(), uuid7(), uuid4()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO concepts (concept_id, canonical_name, kind) VALUES (:a,'a','class'), (:b,'b','class')"
            ),
            {"a": a, "b": b},
        )
        await s.execute(
            text(
                "INSERT INTO concept_edges (edge_id, from_id, to_id, relation, confidence, source) VALUES (:e,:a,:b,'excludes',0.9,'t')"
            ),
            {"e": e, "a": a, "b": b},
        )
    ns = Namespace(action="curate", edge_id=str(e), by="staff-1")
    assert await _run(ns) == 0
    assert await _run(ns) == 2  # no longer proposed: refused, exit code 2
    assert await _run(Namespace(action="list", edge_id=None, by=None)) == 0
