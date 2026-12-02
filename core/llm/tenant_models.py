"""Registering a tenant's model with LiteLLM, testing it, and removing it.

LiteLLM stores the provider key encrypted (LITELLM_SALT_KEY). We keep only the alias and the id
it returns. This module is the only code that sends a tenant's key anywhere.

ponytail: authenticates to the proxy with the master key, like client.py. A narrower admin key
needs a secret store (Phase G).
"""

from dataclasses import dataclass
from typing import Any

import httpx

from core.config.catalog import CatalogEntry
from core.config.settings import Settings
from core.config.tasks import Task
from core.llm.credentials import ModelCredentials
from core.llm.errors import GatewayError, ProviderRejectedError
from core.models.ids import uuid7

PROBE_PROMPT = "Reply with the single word: ok"


@dataclass(frozen=True)
class RegisteredModel:
    alias: str
    litellm_model_id: str


def new_alias(tenant_id: str, task: Task) -> str:
    """Tenant-named so a model is traceable to its owner in the proxy's own listing."""
    return f"{tenant_id}-{task.value}-{uuid7().hex[-8:]}"


def build_litellm_params(entry: CatalogEntry, creds: ModelCredentials) -> dict[str, Any]:
    model = entry.litellm_model
    if creds.deployment:
        model = model.replace("{deployment}", creds.deployment)
    params: dict[str, Any] = {"model": model, "api_key": creds.api_key.get_secret_value()}
    for name in ("api_base", "api_version", "aws_region_name"):
        if (value := getattr(creds, name)) is not None:
            params[name] = value
    return params


def _headers(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.litellm_master_key.get_secret_value()}"}


async def register_tenant_model(
    http: httpx.AsyncClient,
    settings: Settings,
    alias: str,
    params: dict[str, Any],
) -> RegisteredModel:
    body = {"model_name": alias, "litellm_params": params, "model_info": {}}
    try:
        resp = await http.post(
            f"{settings.litellm_url}/model/new",
            json=body,
            headers=_headers(settings),
            timeout=settings.llm_timeout_seconds,
        )
        resp.raise_for_status()
        return RegisteredModel(alias, str(resp.json()["model_id"]))
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise GatewayError(f"registering a model failed: {exc.__class__.__name__}") from exc


async def remove_tenant_model(
    http: httpx.AsyncClient, settings: Settings, litellm_model_id: str
) -> None:
    """Idempotent: a model that is already gone counts as removed."""
    try:
        resp = await http.post(
            f"{settings.litellm_url}/model/delete",
            json={"id": litellm_model_id},
            headers=_headers(settings),
            timeout=settings.llm_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise GatewayError(f"removing a model failed: {exc.__class__.__name__}") from exc
    if resp.status_code == 404 or (resp.status_code == 400 and _is_missing(resp)):
        return
    if resp.status_code >= 400:
        raise GatewayError(f"removing a model failed: HTTP {resp.status_code}")


def _is_missing(resp: httpx.Response) -> bool:
    text = resp.text.lower()
    return "not found" in text or "does not exist" in text


def _reason(status: int) -> str:
    if status in (401, 403):
        return "the provider rejected the key or this account has no access to the model"
    if status == 404:
        return "the model or region was not found for this account"
    if status == 429:
        return "the provider rate-limited the test call; try again shortly"
    return f"the test call failed (HTTP {status})"


async def probe_model(http: httpx.AsyncClient, settings: Settings, alias: str) -> None:
    """One small call through the alias. Never surfaces the provider's own error text."""
    body = {
        "model": alias,
        "messages": [{"role": "user", "content": PROBE_PROMPT}],
        "max_tokens": 16,
    }
    try:
        resp = await http.post(
            f"{settings.litellm_url}/v1/chat/completions",
            json=body,
            headers=_headers(settings),
            timeout=settings.llm_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise GatewayError(f"test call failed: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise ProviderRejectedError(_reason(_provider_status(resp)))


def _provider_status(resp: httpx.Response) -> int:
    """LiteLLM wraps provider failures; its error body usually carries the provider's status."""
    try:
        code = resp.json()["error"]["code"]
        return int(code)
    except (KeyError, TypeError, ValueError):
        return resp.status_code
