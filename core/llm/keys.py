"""Virtual keys: one per tenant x task, with an rpm limit and a daily budget (docs/10)."""

import hashlib
from dataclasses import dataclass

import httpx
from pydantic import SecretStr

from core.config.settings import Settings
from core.config.tasks import Task
from core.llm.errors import GatewayError
from core.models.offboarding import NewKey

RETIRED_TASKS = ("classify",)  # ADR 0056 layer B; never reused as a task name


@dataclass(frozen=True)
class ProvisionedKey:
    task: Task
    key: SecretStr  # hand to the caller's secret store; only its hash is persisted
    key_hash: str


def key_alias(tenant_id: str, task: Task) -> str:
    return f"{tenant_id}:{task.value}"


async def provision_virtual_keys(
    http: httpx.AsyncClient, settings: Settings, tenant_id: str
) -> list[ProvisionedKey]:
    auth = {"Authorization": f"Bearer {settings.litellm_master_key.get_secret_value()}"}
    keys: list[ProvisionedKey] = []
    for task, cfg in settings.task_models.items():
        body = {
            "key_alias": key_alias(tenant_id, task),
            "models": [cfg.alias, *cfg.fallbacks],
            "rpm_limit": settings.key_rpm_limit,
            "max_budget": float(settings.key_daily_budget_usd),
            "budget_duration": "1d",
            "metadata": {"tenant_id": tenant_id, "task": task.value},
        }
        data = await _post(http, f"{settings.litellm_url}/key/generate", body, auth)
        raw = data["key"]
        keys.append(ProvisionedKey(task, SecretStr(raw), hashlib.sha256(raw.encode()).hexdigest()))
    return keys


async def revoke_virtual_keys(http: httpx.AsyncClient, settings: Settings, tenant_id: str) -> None:
    auth = {"Authorization": f"Bearer {settings.litellm_master_key.get_secret_value()}"}
    aliases = [key_alias(tenant_id, task) for task in settings.task_models]
    await _post(http, f"{settings.litellm_url}/key/delete", {"key_aliases": aliases}, auth)
    await _revoke_retired(http, settings, tenant_id, auth)


async def _revoke_retired(
    http: httpx.AsyncClient, settings: Settings, tenant_id: str, auth: dict[str, str]
) -> None:
    """A tenant made before a task was retired still holds a live key for it; offboarding must end it.
    A tenant made after holds none, so the gateway refuses the alias: only that refusal is expected."""
    retired = [f"{tenant_id}:{task}" for task in RETIRED_TASKS]
    try:
        await _post(http, f"{settings.litellm_url}/key/delete", {"key_aliases": retired}, auth)
    except GatewayError as exc:
        cause = exc.__cause__
        # VERIFY: LiteLLM answers an unknown alias with a 4xx (docs/verify.md, ADR 0056 layer B)
        if not (isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code < 500):
            raise


async def _post(
    http: httpx.AsyncClient, url: str, body: dict[str, object], headers: dict[str, str]
) -> dict[str, str]:
    try:
        resp = await http.post(url, json=body, headers=headers)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise GatewayError(f"key management call failed: {exc.__class__.__name__}") from exc
    return resp.json()  # type: ignore[no-any-return]


class GatewayKeys:
    """The gateway's virtual keys as one port for offboarding (core/models/offboarding.py)."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._settings = settings

    async def provision_tenant(self, tenant_id: str) -> list[NewKey]:
        made = await provision_virtual_keys(self._http, self._settings, tenant_id)
        return [NewKey(k.task.value, k.key.get_secret_value(), k.key_hash) for k in made]

    async def revoke_tenant(self, tenant_id: str) -> int:
        await revoke_virtual_keys(self._http, self._settings, tenant_id)
        return len(self._settings.task_models)
