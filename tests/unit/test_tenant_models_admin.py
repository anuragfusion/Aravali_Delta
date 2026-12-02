import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from core.config.catalog import load_catalog
from core.config.tasks import Task
from core.llm.credentials import ModelCredentials
from core.llm.errors import GatewayError, ProviderRejectedError
from core.llm.tenant_models import (
    build_litellm_params,
    new_alias,
    probe_model,
    register_tenant_model,
    remove_tenant_model,
)
from tests.conftest import build_settings

pytestmark = pytest.mark.unit

S = build_settings()
CAT = load_catalog()


def client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_aliases_are_tenant_named_task_scoped_and_unique() -> None:
    a, b = new_alias("agy_a", Task.EXTRACT), new_alias("agy_a", Task.EXTRACT)
    assert a.startswith("agy_a-extract-") and a != b


def test_params_for_a_plain_provider() -> None:
    entry = next(m for m in CAT.models if m.provider == "openai")
    params = build_litellm_params(entry, ModelCredentials(SecretStr("sk-abcdefghij")))
    assert params == {"model": entry.litellm_model, "api_key": "sk-abcdefghij"}


def test_params_fill_the_azure_deployment_and_pass_base_and_version() -> None:
    entry = next(m for m in CAT.models if m.provider == "azure")
    creds = ModelCredentials(
        SecretStr("k" * 20), "https://a.openai.azure.com", "2024-08-01", "my-dep"
    )
    params = build_litellm_params(entry, creds)
    assert params["model"] == "azure/my-dep"
    assert params["api_base"] == "https://a.openai.azure.com"
    assert params["api_version"] == "2024-08-01"
    assert "{" not in params["model"]


def test_params_for_bedrock_carry_the_region() -> None:
    entry = next(m for m in CAT.models if m.provider == "bedrock")
    params = build_litellm_params(
        entry, ModelCredentials(SecretStr("t" * 20), aws_region_name="us-east-1")
    )
    assert params["aws_region_name"] == "us-east-1"


async def test_register_posts_to_model_new_and_returns_the_proxy_id() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"model_id": "mid-1"})

    got = await register_tenant_model(
        client(handler), S, "agy_a-extract-1", {"model": "m", "api_key": "k"}
    )
    assert (got.alias, got.litellm_model_id) == ("agy_a-extract-1", "mid-1")
    assert seen[0].url.path == "/model/new"
    assert json.loads(seen[0].content)["model_name"] == "agy_a-extract-1"


async def test_register_failure_is_a_gateway_error_that_does_not_leak_the_key() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom sk-SECRET-KEY-123")

    with pytest.raises(GatewayError) as err:
        await register_tenant_model(
            client(handler), S, "a", {"model": "m", "api_key": "sk-SECRET-KEY-123"}
        )
    assert "SECRET" not in str(err.value)


@pytest.mark.parametrize(
    ("status", "text", "ok"),
    [
        (200, "", True),
        (404, "", True),
        (400, "Model not found", True),
        (500, "x", False),
        (400, "bad", False),
    ],
)
async def test_remove_is_idempotent_for_a_missing_model(status: int, text: str, ok: bool) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=text)

    if ok:
        await remove_tenant_model(client(handler), S, "mid")
    else:
        with pytest.raises(GatewayError):
            await remove_tenant_model(client(handler), S, "mid")


@pytest.mark.parametrize(
    ("status", "needle"),
    [
        (401, "rejected the key"),
        (403, "rejected the key"),
        (404, "not found"),
        (429, "rate-limited"),
        (500, "HTTP 500"),
    ],
)
async def test_probe_failure_maps_to_a_safe_reason(status: int, needle: str) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, json={"error": {"message": "key sk-LEAKY-1234", "code": str(status)}}
        )

    with pytest.raises(ProviderRejectedError) as err:
        await probe_model(client(handler), S, "alias")
    assert needle in err.value.reason and "LEAKY" not in err.value.reason


async def test_probe_uses_the_given_alias_and_a_tiny_request() -> None:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": []})

    await probe_model(client(handler), S, "agy_a-extract-1")
    assert seen[0]["model"] == "agy_a-extract-1" and seen[0]["max_tokens"] <= 32


async def test_probe_network_failure_is_a_gateway_error_not_a_provider_rejection() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(GatewayError):
        await probe_model(client(handler), S, "alias")
