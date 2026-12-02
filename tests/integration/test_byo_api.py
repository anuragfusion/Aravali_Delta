"""Tenant-supplied models end to end: real API and Postgres, a fake LiteLLM that can fail."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio

from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories.tenant_models import fetch_active_alias
from core.models.context import TenantContext
from tests.factories import make_tenant
from tests.fakes import FakeLitellm, make_app, token_for

pytestmark = pytest.mark.integration

GOOD, BAD = "sk-good-" + "a" * 20, "bad-" + "b" * 20


class Env:
    def __init__(self, settings: Settings, fake: FakeLitellm, tenant: str, engines: Any) -> None:
        self.settings, self.fake, self.tenant, self.engines = settings, fake, tenant, engines
        self.app = make_app(settings, fake)
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://t"
        )

    def h(self, **claims: Any) -> dict[str, str]:
        return {"Authorization": "Bearer " + token_for(self.settings, self.tenant, **claims)}

    async def add(self, key: str = GOOD, **over: Any) -> httpx.Response:
        body = {"task": "extract", "catalog_id": "openai-gpt-5-4", "label": "mine", "api_key": key}
        return await self.http.post("/v1/tenant/models", json=body | over, headers=self.h())

    async def models(self) -> list[dict[str, Any]]:
        return (await self.http.get("/v1/tenant/models", headers=self.h())).json()  # type: ignore[no-any-return]

    async def active_alias(self, task: str = "extract") -> str | None:
        async with tenant_session(self.engines[DbRole.TENANT], TenantContext(self.tenant)) as s:
            return await fetch_active_alias(s, self.tenant, task)


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> AsyncIterator[Env]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    e = Env(settings, FakeLitellm(), tenant, engines)
    yield e
    await e.http.aclose()
    await e.app.state.engine.dispose()


async def test_catalog_lists_providers_and_no_secrets(env: Env) -> None:
    res = await env.http.get("/v1/model-catalog", headers=env.h())
    assert res.status_code == 200
    body = res.json()
    assert {m["provider"] for m in body["models"]} >= {"openai", "azure", "bedrock", "gemini"}
    assert set(body["tasks"]) == {"extract", "classify"}
    assert "litellm_model" not in res.text


async def test_add_saves_a_tested_model_inactive_and_never_returns_the_key(env: Env) -> None:
    res = await env.add()
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["is_active"] is False and out["label"] == "mine"
    assert GOOD not in res.text and not {"api_key", "alias", "litellm_model_id"} & set(out)
    listing = await env.http.get("/v1/tenant/models", headers=env.h())
    assert GOOD not in listing.text
    (registered,) = env.fake.models.values()
    assert registered["api_key"] == GOOD  # the key reached the gateway, and only there
    assert await env.active_alias() is None  # saved is not the same as in use


async def test_add_with_activate_makes_it_the_active_model(env: Env) -> None:
    res = await env.add(activate=True)
    assert res.json()["is_active"] is True
    (registered,) = env.fake.models.values()
    assert await env.active_alias() == registered["model_name"]


async def test_switching_keeps_exactly_one_active_per_task(env: Env) -> None:
    first = (await env.add(activate=True, label="one")).json()["id"]
    second = (await env.add(activate=True, label="two")).json()["id"]
    active = [m for m in await env.models() if m["is_active"]]
    assert [m["id"] for m in active] == [second]
    res = await env.http.post(f"/v1/tenant/models/{first}/activate", headers=env.h())
    assert res.status_code == 204
    active = [m for m in await env.models() if m["is_active"]]
    assert [m["id"] for m in active] == [first]


async def test_tasks_are_independent(env: Env) -> None:
    await env.add(activate=True, task="extract")
    await env.add(activate=True, task="classify", label="c")
    assert len([m for m in await env.models() if m["is_active"]]) == 2


async def test_deactivate_returns_the_task_to_the_default_but_keeps_the_model(env: Env) -> None:
    await env.add(activate=True)
    res = await env.http.post("/v1/tenant/models/deactivate?task=extract", headers=env.h())
    assert res.status_code == 204
    assert await env.active_alias() is None and len(await env.models()) == 1
    assert len(env.fake.models) == 1  # still registered, ready to switch back


async def test_a_rejected_key_saves_nothing_and_leaves_nothing_in_the_gateway(env: Env) -> None:
    res = await env.add(key=BAD)
    assert res.status_code == 422 and "rejected the key" in res.json()["detail"]
    assert BAD not in res.text
    assert await env.models() == [] and env.fake.models == {}


async def test_a_gateway_outage_is_a_502_and_saves_nothing(env: Env) -> None:
    env.fake.fail_register = True
    res = await env.add()
    assert res.status_code == 502 and await env.models() == []


async def test_replace_key_swaps_the_registration_and_removes_the_old_key(env: Env) -> None:
    mid = (await env.add(activate=True)).json()["id"]
    (old_id,) = env.fake.models
    old_alias = await env.active_alias()
    res = await env.http.put(
        f"/v1/tenant/models/{mid}/key", json={"api_key": "sk-new-" + "c" * 20}, headers=env.h()
    )
    assert res.status_code == 204
    assert old_id not in env.fake.models and len(env.fake.models) == 1
    assert (await env.active_alias()) not in (None, old_alias)  # the active alias moved with it
    assert next(iter(env.fake.models.values()))["api_key"].startswith("sk-new-")


async def test_a_bad_replacement_key_leaves_the_working_one_in_place(env: Env) -> None:
    mid = (await env.add(activate=True)).json()["id"]
    before, alias = dict(env.fake.models), await env.active_alias()
    res = await env.http.put(f"/v1/tenant/models/{mid}/key", json={"api_key": BAD}, headers=env.h())
    assert res.status_code == 422
    assert env.fake.models == before and await env.active_alias() == alias


async def test_remove_deletes_the_gateway_model_then_the_row(env: Env) -> None:
    mid = (await env.add(activate=True)).json()["id"]
    res = await env.http.delete(f"/v1/tenant/models/{mid}", headers=env.h())
    assert res.status_code == 204
    assert env.fake.models == {} and await env.models() == []
    assert await env.active_alias() is None  # removing the active model returns to the default


async def test_if_the_gateway_cannot_delete_the_row_is_kept_so_it_can_be_retried(env: Env) -> None:
    mid = (await env.add()).json()["id"]
    env.fake.fail_delete = True
    res = await env.http.delete(f"/v1/tenant/models/{mid}", headers=env.h())
    assert res.status_code == 502 and len(await env.models()) == 1
    env.fake.fail_delete = False
    assert (await env.http.delete(f"/v1/tenant/models/{mid}", headers=env.h())).status_code == 204


async def test_the_per_tenant_limit_is_enforced(settings: Settings, engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    e = Env(settings.model_copy(update={"max_tenant_models": 2}), FakeLitellm(), tenant, engines)
    try:
        assert (await e.add(label="1")).status_code == 201
        assert (await e.add(label="2")).status_code == 201
        res = await e.add(label="3")
        assert res.status_code == 409 and len(e.fake.models) == 2
    finally:
        await e.http.aclose()
        await e.app.state.engine.dispose()


@pytest.mark.parametrize(
    "over",
    [
        {"catalog_id": "not-in-catalog"},
        {"task": "embed"},
        {"task": "rerank"},
        {"api_base": "https://evil.example.com"},  # a field this entry does not take
        {"label": ""},
        {"label": "x" * 81},
        {"surprise": 1},
    ],
)
async def test_bad_requests_are_rejected_and_nothing_is_registered(
    env: Env, over: dict[str, Any]
) -> None:
    res = await env.add(**over)
    assert res.status_code == 422
    assert env.fake.models == {} and await env.models() == []


async def test_azure_base_url_outside_azure_is_refused(env: Env) -> None:
    body = {
        "deployment": "d1",
        "api_version": "2024-08-01",
        "api_base": "https://169.254.169.254",
    }
    res = await env.add(catalog_id="azure-openai-deployment", **body)
    assert res.status_code == 422 and env.fake.models == {}


async def test_unknown_ids_are_404(env: Env) -> None:
    ghost = "00000000-0000-4000-8000-000000000000"
    for method, path in (
        ("post", f"/v1/tenant/models/{ghost}/activate"),
        ("delete", f"/v1/tenant/models/{ghost}"),
    ):
        assert (await getattr(env.http, method)(path, headers=env.h())).status_code == 404
