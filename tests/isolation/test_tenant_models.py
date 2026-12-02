"""Tenant-supplied models never cross tenants (docs/decisions/0011). NEVER DELETED.

Isolation here rests on RLS plus the explicit tenant filter, because the gateway still uses the
master key. These tests are what makes that acceptable.
"""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories.tenant_models import (
    fetch_active_alias,
    fetch_tenant_model,
    fetch_tenant_models,
)
from core.models.context import TenantContext
from tests.factories import make_tenant, new_tenant_id
from tests.fakes import FakeLitellm, make_app, token_for

pytestmark = pytest.mark.isolation

KEY = "sk-good-" + "z" * 20


class Two:
    """Two agencies sharing one fake gateway, each with an active extract model."""

    def __init__(self) -> None:
        self.fake = FakeLitellm()
        self.ids: dict[str, str] = {}
        self.aliases: dict[str, str] = {}


@pytest_asyncio.fixture(scope="module")
async def world(settings: Settings, engines: Any) -> AsyncIterator[tuple[Two, Any, dict[str, str]]]:
    two = Two()
    tenants: dict[str, str] = {}
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for name in ("A", "B"):
            tenants[name] = await make_tenant(s, new_tenant_id())
    app = make_app(settings, two.fake)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    for name, tid in tenants.items():
        res = await http.post(
            "/v1/tenant/models",
            json={
                "task": "extract",
                "catalog_id": "openai-gpt-5-4",
                "label": name,
                "api_key": KEY,
                "activate": True,
            },
            headers={"Authorization": "Bearer " + token_for(settings, tid)},
        )
        assert res.status_code == 201, res.text
        two.ids[name] = res.json()["id"]
    async with tenant_session(engines[DbRole.API], TenantContext(tenants["A"])) as s:
        two.aliases["A"] = (await fetch_active_alias(s, tenants["A"], "extract")) or ""
    async with tenant_session(engines[DbRole.API], TenantContext(tenants["B"])) as s:
        two.aliases["B"] = (await fetch_active_alias(s, tenants["B"], "extract")) or ""
    yield two, http, tenants
    await http.aclose()
    await app.state.engine.dispose()


def auth(settings: Settings, tenant: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token_for(settings, tenant)}


async def test_each_tenant_has_its_own_distinct_active_alias(world: Any) -> None:
    two, _, tenants = world
    assert two.aliases["A"] and two.aliases["B"] and two.aliases["A"] != two.aliases["B"]
    assert tenants["A"] in two.aliases["A"] and tenants["B"] in two.aliases["B"]


async def test_a_tenant_never_sees_the_others_models(world: Any, settings: Settings) -> None:
    two, http, tenants = world
    seen = (await http.get("/v1/tenant/models", headers=auth(settings, tenants["B"]))).json()
    assert [m["id"] for m in seen] == [two.ids["B"]]


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", "/v1/tenant/models/{id}/activate"), ("delete", "/v1/tenant/models/{id}")],
)
async def test_another_tenants_model_id_is_a_404_and_changes_nothing(
    method: str, path: str, world: Any, settings: Settings
) -> None:
    two, http, tenants = world
    before = dict(two.fake.models)
    res = await getattr(http, method)(
        path.format(id=two.ids["A"]), headers=auth(settings, tenants["B"])
    )
    assert res.status_code == 404
    assert two.fake.models == before  # nothing was removed from the gateway either


async def test_another_tenants_model_key_cannot_be_replaced(world: Any, settings: Settings) -> None:
    two, http, tenants = world
    before = dict(two.fake.models)
    res = await http.put(
        f"/v1/tenant/models/{two.ids['A']}/key",
        json={"api_key": "sk-hijack-" + "x" * 20},
        headers=auth(settings, tenants["B"]),
    )
    assert res.status_code == 404 and two.fake.models == before


async def test_the_resolver_cannot_be_pointed_at_another_tenant(world: Any, engines: Any) -> None:
    """Even when the caller passes A's id, B's context hides A's rows (RLS)."""
    two, _, tenants = world
    async with tenant_session(engines[DbRole.TENANT], TenantContext(tenants["B"])) as s:
        assert await fetch_active_alias(s, tenants["A"], "extract") is None
        assert await fetch_tenant_models(s, tenants["A"]) == []
        assert await fetch_tenant_model(s, tenants["A"], UUID(two.ids["A"])) is None
        assert await fetch_active_alias(s, tenants["B"], "extract") == two.aliases["B"]


async def test_a_tenant_with_no_models_resolves_to_nothing(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        lone = await make_tenant(s)
    async with tenant_session(engines[DbRole.TENANT], TenantContext(lone)) as s:
        assert await fetch_active_alias(s, lone, "extract") is None
        assert await fetch_active_alias(s, lone, "classify") is None


async def test_without_a_tenant_context_nothing_is_readable(world: Any, engines: Any) -> None:
    for role in (DbRole.API, DbRole.TENANT):
        try:
            async with plain_session(engines[role]) as s:
                rows = (await s.execute(text("SELECT alias FROM tenant_models"))).all()
        except DBAPIError:
            continue  # failing closed is fine
        assert rows == []


async def test_the_tenant_worker_can_read_but_never_write(world: Any, engines: Any) -> None:
    _, _, tenants = world
    with pytest.raises(DBAPIError):
        async with tenant_session(engines[DbRole.TENANT], TenantContext(tenants["A"])) as s:
            await s.execute(text("UPDATE tenant_models SET label = 'hax'"))
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await s.scalar(text("SELECT count(*) FROM tenant_models WHERE label = 'hax'")) == 0


async def test_the_global_worker_has_no_access_to_tenant_models(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        has = await s.scalar(
            text("SELECT has_table_privilege('aravali_global', 'tenant_models', 'SELECT')")
        )
    assert has is False


async def test_one_tenant_cannot_write_a_row_for_another(world: Any, engines: Any) -> None:
    _, _, tenants = world
    with pytest.raises(DBAPIError):
        async with tenant_session(engines[DbRole.API], TenantContext(tenants["A"])) as s:
            await s.execute(
                text(
                    "INSERT INTO tenant_models (model_row_id, tenant_id, task, catalog_id, label, alias,"
                    " litellm_model_id, is_active, created_at, verified_at) VALUES (gen_random_uuid(),"
                    " :t, 'extract', 'c', 'l', 'stolen-alias', 'x', false, now(), now())"
                ),
                {"t": tenants["B"]},
            )


async def test_the_database_allows_only_one_active_model_per_task(world: Any, engines: Any) -> None:
    _, _, tenants = world
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "INSERT INTO tenant_models (model_row_id, tenant_id, task, catalog_id, label, alias,"
                    " litellm_model_id, is_active, created_at, verified_at) VALUES (gen_random_uuid(),"
                    " :t, 'extract', 'c', 'l', 'second-active', 'x', true, now(), now())"
                ),
                {"t": tenants["A"]},
            )


@pytest.mark.parametrize("task", ["embed", "rerank", "answer"])
async def test_only_extract_and_classify_can_be_stored(task: str, world: Any, engines: Any) -> None:
    _, _, tenants = world
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "INSERT INTO tenant_models (model_row_id, tenant_id, task, catalog_id, label, alias,"
                    " litellm_model_id, is_active, created_at, verified_at) VALUES (gen_random_uuid(),"
                    " :t, :task, 'c', 'l', :alias, 'x', false, now(), now())"
                ),
                {"t": tenants["A"], "task": task, "alias": f"a-{task}"},
            )


async def test_global_can_never_own_a_tenant_model(engines: Any) -> None:
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "INSERT INTO tenant_models (model_row_id, tenant_id, task, catalog_id, label, alias,"
                    " litellm_model_id, is_active, created_at, verified_at) VALUES (gen_random_uuid(),"
                    " 'GLOBAL', 'extract', 'c', 'l', 'global-alias', 'x', false, now(), now())"
                )
            )


async def test_no_response_or_listing_contains_a_key_alias_or_gateway_id(
    world: Any, settings: Settings
) -> None:
    two, http, tenants = world
    body = (await http.get("/v1/tenant/models", headers=auth(settings, tenants["A"]))).text
    for secret in (KEY, two.aliases["A"], *two.fake.models):
        assert secret not in body
