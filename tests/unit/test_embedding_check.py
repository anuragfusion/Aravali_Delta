"""The configured embedding model must be the one the gateway really runs behind `embed`."""

import httpx
import pytest

from core.config.settings import Settings
from core.llm.embedding_check import EmbeddingModelMismatch, assert_embedding_model
from core.llm.errors import GatewayError

pytestmark = pytest.mark.unit


def gateway(entries: list[dict[str, object]] | None, status: int = 200) -> httpx.AsyncClient:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/model/info" and req.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(status, json={"data": entries or []})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def entry(alias: str, model: str) -> dict[str, object]:
    return {"model_name": alias, "litellm_params": {"model": model}}


async def test_the_configured_model_matching_the_gateway_passes(settings: Settings) -> None:
    http = gateway([entry("rerank", "x/other"), entry("embed", settings.embedding_model)])
    await assert_embedding_model(http, settings)


async def test_a_different_model_behind_the_alias_fails_loudly_naming_both(
    settings: Settings,
) -> None:
    http = gateway([entry("embed", "ollama/some-other-model")])
    with pytest.raises(EmbeddingModelMismatch) as e:
        await assert_embedding_model(http, settings)
    assert settings.embedding_model in str(e.value) and "some-other-model" in str(e.value)


async def test_an_alias_the_gateway_does_not_list_is_a_failure_not_a_pass(
    settings: Settings,
) -> None:
    with pytest.raises(EmbeddingModelMismatch):
        await assert_embedding_model(gateway([entry("rerank", "x")]), settings)


async def test_an_ambiguous_alias_is_a_failure(settings: Settings) -> None:
    """Two deployments behind one alias would mix two vector spaces into one index."""
    http = gateway([entry("embed", settings.embedding_model), entry("embed", "ollama/other")])
    with pytest.raises(EmbeddingModelMismatch):
        await assert_embedding_model(http, settings)


async def test_a_gateway_error_is_not_read_as_a_match(settings: Settings) -> None:
    with pytest.raises(GatewayError):
        await assert_embedding_model(gateway(None, status=500), settings)


async def test_a_gateway_that_is_still_starting_is_retried_but_a_mismatch_is_not(
    settings: Settings,
) -> None:
    from core.llm.embedding_check import wait_for_embedding_model

    calls = {"n": 0}

    def flaky(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": [entry("embed", settings.embedding_model)]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(flaky))
    await wait_for_embedding_model(http, settings, attempts=5, delay=0)
    assert calls["n"] == 3

    wrong = gateway([entry("embed", "ollama/other")])
    with pytest.raises(EmbeddingModelMismatch):
        await wait_for_embedding_model(wrong, settings, attempts=5, delay=0)


async def test_a_gateway_that_never_comes_up_ends_in_a_failure(settings: Settings) -> None:
    from core.llm.embedding_check import wait_for_embedding_model

    with pytest.raises(GatewayError):
        await wait_for_embedding_model(gateway(None, status=503), settings, attempts=3, delay=0)
