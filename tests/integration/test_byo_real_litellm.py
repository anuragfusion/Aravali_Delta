"""Against the REAL LiteLLM proxy (skipped when it is not running). Uses an invalid key, so no
provider is billed: the point is that a bad key is refused with a safe reason and leaves nothing
behind in the proxy or the database."""

from typing import Any

import httpx
import pytest
import pytest_asyncio

from api.main import create_app  # noqa: I001
from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.factories import make_tenant
from tests.fakes import token_for, trust_test_issuer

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
    app = trust_test_issuer(create_app(settings))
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


async def test_the_configured_embedding_model_is_what_the_real_gateway_runs(
    settings: Settings,
) -> None:
    """The one check that can fail for a real reason: settings and ops/litellm/config.yaml agree."""
    if not await proxy_up(settings):
        pytest.skip("LiteLLM proxy is not running")
    from core.llm.embedding_check import assert_embedding_model

    async with httpx.AsyncClient() as http:
        await assert_embedding_model(http, settings)


async def test_a_real_embedding_survives_the_text_literal_into_a_halfvec(
    settings: Settings, engines: Any
) -> None:
    """Real model output has tiny values (1e-05) and 1024 dimensions: the literal must round-trip."""
    if not await proxy_up(settings):
        pytest.skip("LiteLLM proxy is not running")
    from sqlalchemy import text

    from core.db.repositories.vectors import vector_literal
    from core.llm.client import LlmGateway
    from core.models.context import CallScope
    from core.models.ids import uuid7

    async def drop(_: object) -> None:
        return None

    async with httpx.AsyncClient() as http:
        gateway = LlmGateway(settings, http, drop)  # type: ignore[arg-type]
        (vec,) = await gateway.llm_embed(
            ["roofing contractors general liability"], CallScope("GLOBAL", str(uuid7()))
        )
    assert len(vec) == settings.embed_dim
    async with plain_session(engines[DbRole.SERVICE]) as s:
        dims = await s.scalar(
            text("SELECT vector_dims(CAST(:v AS halfvec))"), {"v": vector_literal(vec)}
        )
    assert dims == settings.embed_dim


async def test_a_real_embedding_model_finds_a_paraphrase_in_the_top_three(
    settings: Settings, engines: Any
) -> None:
    """The one retrieval test that depends on model quality: skipped when the gateway is down. The
    chunks and the question share no content word, so only the embedding can connect them."""
    if not await proxy_up(settings):
        pytest.skip("LiteLLM proxy is not running")
    from core.db.repositories.vectors import vector_literal
    from core.llm.client import LlmGateway
    from core.models.context import CallScope, TenantContext
    from core.models.ids import uuid7
    from core.retrieval.scope import RetrievalDeps, search_scopes
    from tests.search_helpers import World

    async def drop(_: object) -> None:
        return None

    rows = {
        "decline": "We do not write apartment complexes or other habitational risks.",
        "auto": "Commercial auto is available for fleets of up to twenty vehicles.",
        "wc": "Workers compensation requires a three year loss history.",
        "cyber": "Cyber liability limits are capped at one million dollars.",
        "bop": "A businessowners policy is offered to small retail shops.",
    }
    w = await World(engines, settings).build()
    async with httpx.AsyncClient(timeout=120) as http:
        gateway = LlmGateway(settings, http, drop)  # type: ignore[arg-type]
        scope = CallScope("GLOBAL", str(uuid7()))
        vectors = await gateway.llm_embed(list(rows.values()), scope)
        (q,) = await gateway.llm_embed(["Will the carrier insure multi-family housing?"], scope)
    chunk = {}
    for (key, body), v in zip(rows.items(), vectors, strict=True):
        chunk[key] = await w.add("g", body, vector_literal(v), jurisdictions=())
    deps = RetrievalDeps(engines[DbRole.API], None, w.settings)
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("x", vector_literal(q)), k=3
    )
    assert chunk["decline"] in [h.chunk_id for h in result.hits]
