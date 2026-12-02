"""Against the REAL LiteLLM proxy (skipped when it is not running). Uses an invalid key, so no
provider is billed: the point is that a bad key is refused with a safe reason and leaves nothing
behind in the proxy or the database."""

import httpx
import pytest
import pytest_asyncio

from api.main import create_app  # noqa: I001
from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.factories import make_tenant
from tests.fakes import token_for

pytestmark = pytest.mark.integration

BAD_KEY = "sk-INVALID-" + "q" * 24


async def proxy_up(settings: Settings) -> bool:
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            return (await c.get(f"{settings.litellm_url}/health/liveliness")).status_code == 200
    except httpx.HTTPError:
        return False


async def registered_aliases(settings: Settings) -> set[str]:
    headers = {"Authorization": f"Bearer {settings.litellm_master_key.get_secret_value()}"}
    async with httpx.AsyncClient(timeout=15) as c:
        data = (await c.get(f"{settings.litellm_url}/model/info", headers=headers)).json()["data"]
    return {m["model_name"] for m in data}


@pytest_asyncio.fixture
async def live(settings: Settings, engines: dict[DbRole, object]):  # type: ignore[no-untyped-def]
    if not await proxy_up(settings):
        pytest.skip("LiteLLM is not running (make dev)")
    async with plain_session(engines[DbRole.SERVICE]) as s:  # type: ignore[arg-type]
        tenant = await make_tenant(s)
    app = create_app(settings)
    http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=90
    )
    yield http, tenant
    await http.aclose()
    await app.state.http.aclose()
    await app.state.engine.dispose()


async def test_an_invalid_openai_key_is_refused_safely_and_leaves_nothing(
    live,
    settings: Settings,  # type: ignore[no-untyped-def]
) -> None:
    http, tenant = live
    before = await registered_aliases(settings)
    res = await http.post(
        "/v1/tenant/models",
        json={"task": "extract", "catalog_id": "openai-gpt-5-4", "label": "x", "api_key": BAD_KEY},
        headers={"Authorization": "Bearer " + token_for(settings, tenant)},
    )
    assert res.status_code == 422, res.text
    assert "rejected the key" in res.json()["detail"]  # the real error mapped to a safe reason
    assert BAD_KEY not in res.text
    assert await registered_aliases(settings) == before  # the failed registration was cleaned up
    rows = await http.get(
        "/v1/tenant/models", headers={"Authorization": "Bearer " + token_for(settings, tenant)}
    )
    assert rows.json() == []
