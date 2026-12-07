"""docs/13: no agency-facing path writes to GLOBAL (invariant 1). `POST /v1/ingest/global` is for
the service role alone. Never deleted."""

from typing import Any

import pytest
import pytest_asyncio

from api.deps.auth import get_service
from core.config.settings import Settings
from tests.fakes import service_token, token_for
from tests.g2d_helpers import body, counts, trigger_env
from tests.route_walk import all_routes, depends_on

pytestmark = pytest.mark.integration
URL = "/v1/ingest/global"


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with trigger_env(settings, engines) as e:
        yield e


def _tokens(settings: Settings) -> dict[str, str | None]:
    return {
        "agency": token_for(settings, "agy_someone"),
        "agency_reviewer": token_for(settings, "agy_someone", role="agency_reviewer"),
        "fbspl_reviewer": service_token(role="fbspl_reviewer"),
        "none": None,
    }


async def test_no_agency_path_can_trigger_a_global_run(env: Any, settings: Settings) -> None:
    before = await counts(env)
    variants: list[dict[str, Any]] = [
        {"json": body(source_id=str(env["source"]))},
        {"json": body(source_id=str(env["source"]), tenant_id="GLOBAL")},
        {"json": body(source_id=str(env["source"]), tenant_id="agy_someone")},
        {"json": body(source_id=str(env["source"])), "params": {"tenant_id": "agy_someone"}},
        {"json": body(source_id=str(env["source"])), "headers": {"X-Tenant-Id": "agy_someone"}},
    ]
    for who, tok in _tokens(settings).items():
        for v in variants:
            headers = {
                **v.get("headers", {}),
                **({"Authorization": f"Bearer {tok}"} if tok else {}),
            }
            r = await env["http"].post(URL, json=v["json"], params=v.get("params"), headers=headers)
            assert r.status_code == (401 if tok is None else 403), (who, v, r.text)
    assert await counts(env) == before  # no run, no document, no source, no object
    assert env["enqueue"].calls == []


def test_every_route_for_global_ingest_depends_on_get_service(env: Any) -> None:
    routes = [r for path, r in all_routes(env["app"].routes) if path == URL]
    assert routes, "POST /v1/ingest/global is not registered"
    for r in routes:
        assert depends_on(r, get_service), r.methods
