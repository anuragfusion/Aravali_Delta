"""POST /v1/tenants and DELETE /v1/tenants/{id}: service-role only (ADR 0031, 0034)."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.models.offboarding import OnboardPorts, Ports
from tests.fakes import FakeLitellm, make_app, service_token, token_for
from tests.offboarding_helpers import FakeStores
from tests.search_helpers import GLOBAL, World, axis

pytestmark = pytest.mark.integration


class Kms:
    async def create_key(self, tenant_id: str) -> str:
        return f"key-{tenant_id}"

    async def revoke_key(self, key_id: str) -> None:
        return None


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    await w.add("a", "a row", axis(0))
    app = make_app(w.settings, FakeLitellm())
    stores = FakeStores()
    app.state.offboard = Ports(cache=stores, gateway_keys=stores, objects=stores, kms=Kms())
    app.state.onboard = OnboardPorts(kms=Kms(), keys=stores, limits=(60, Decimal("5.00")))
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    yield {"http": http, "w": w, "stores": stores, "engines": engines}
    await http.aclose()
    await app.state.engine.dispose()
    await app.state.service_engine.dispose()


def svc(**claims: Any) -> dict[str, str]:
    return {"Authorization": "Bearer " + service_token(**claims)}


async def delete(env: Any, tenant: str, body: Any, headers: dict[str, str]) -> httpx.Response:
    return await env["http"].request("DELETE", f"/v1/tenants/{tenant}", json=body, headers=headers)


async def test_a_service_token_offboards_a_tenant_and_gets_the_receipt(env: Any) -> None:
    a = env["w"].t["a"]
    r = await delete(env, a, {"confirm_id": a}, svc())
    assert r.status_code == 200
    j = r.json()
    assert j["tenant_id"] == a and j["completed"] is True
    stores = {s["store"] for s in j["stores"]}
    assert {"cache", "gateway_keys", "object_storage", "tenants", "postgres.vector_store"} <= stores


async def test_the_confirmation_must_repeat_the_id_it_is_not_a_tenant_field(env: Any) -> None:
    a = env["w"].t["a"]
    assert (await delete(env, a, {"confirm_id": "agy_other"}, svc())).status_code == 400
    assert (await delete(env, a, {}, svc())).status_code == 422
    assert (await delete(env, a, None, svc())).status_code == 422
    assert env["stores"].calls == []  # nothing was touched


async def test_an_agency_token_can_never_offboard_anyone_not_even_itself(env: Any) -> None:
    a = env["w"].t["a"]
    tok = {"Authorization": "Bearer " + token_for(env["w"].settings, a)}
    assert (await delete(env, a, {"confirm_id": a}, tok)).status_code == 403
    assert env["stores"].calls == []


async def test_a_reviewer_token_may_not_offboard_only_the_service_role(env: Any) -> None:
    a = env["w"].t["a"]
    r = await delete(env, a, {"confirm_id": a}, svc(role="fbspl_reviewer"))
    assert r.status_code == 403 and env["stores"].calls == []


async def test_global_cannot_be_offboarded_by_anyone(env: Any) -> None:
    r = await delete(env, GLOBAL, {"confirm_id": GLOBAL}, svc())
    assert r.status_code == 403 and env["stores"].calls == []


async def test_an_unknown_tenant_is_404(env: Any) -> None:
    r = await delete(env, "agy_nosuch", {"confirm_id": "agy_nosuch"}, svc())
    assert r.status_code == 404


async def test_onboarding_creates_a_tenant_and_a_repeat_or_a_retired_id_is_409(env: Any) -> None:
    tid = "agy_new" + uuid4().hex[:8]
    body = {"id": tid, "name": "Fictitious Agency", "country": "US"}
    r = await env["http"].post("/v1/tenants", json=body, headers=svc())
    assert r.status_code == 201
    assert {k["task"] for k in r.json()["keys"]} == {"classify", "extract"}  # the secrets, once
    assert (await env["http"].post("/v1/tenants", json=body, headers=svc())).status_code == 409
    await delete(env, tid, {"confirm_id": tid}, svc())
    assert (await env["http"].post("/v1/tenants", json=body, headers=svc())).status_code == 409


async def test_onboarding_refuses_global_and_a_malformed_id_and_an_agency_token(env: Any) -> None:
    for bad in (GLOBAL, "Agy_X", "agy_a:b"):
        r = await env["http"].post("/v1/tenants", json={"id": bad, "name": "x"}, headers=svc())
        assert r.status_code == 422, bad
    tok = {"Authorization": "Bearer " + token_for(env["w"].settings, env["w"].t["a"])}
    assert (
        await env["http"].post("/v1/tenants", json={"id": "agy_zz", "name": "x"}, headers=tok)
    ).status_code == 403


async def test_a_tenant_being_offboarded_gets_403_on_every_agency_endpoint(env: Any) -> None:
    a = env["w"].t["a"]
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE tenants SET status = 'offboarding' WHERE tenant_id = :t"), {"t": a}
        )
    tok = {"Authorization": "Bearer " + token_for(env["w"].settings, a)}
    r = await env["http"].post("/v1/retrieve", json={"query": "x"}, headers=tok)
    assert r.status_code == 403
