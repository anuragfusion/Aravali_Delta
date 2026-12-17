import hashlib
import json
from typing import Any

import httpx
import pytest

from core.config.tasks import Task
from core.llm.errors import GatewayError
from core.llm.keys import key_alias, provision_virtual_keys, revoke_virtual_keys
from tests.conftest import build_settings

pytestmark = pytest.mark.unit


def client(calls: list[httpx.Request], status: int = 200) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, json={"key": f"sk-{len(calls)}"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_one_key_per_task_with_limits_and_alias() -> None:
    calls: list[httpx.Request] = []
    s = build_settings(key_rpm_limit=30)
    keys = await provision_virtual_keys(client(calls), s, "agy_a")
    assert {k.task for k in keys} == set(Task) and len(calls) == len(Task)
    bodies: list[dict[str, Any]] = [json.loads(c.content) for c in calls]
    assert {b["key_alias"] for b in bodies} == {key_alias("agy_a", t) for t in Task}
    assert all(b["rpm_limit"] == 30 and b["budget_duration"] == "1d" for b in bodies)
    assert all(b["metadata"]["tenant_id"] == "agy_a" for b in bodies)


async def test_each_key_may_use_its_task_alias_and_fallbacks_only() -> None:
    calls: list[httpx.Request] = []
    await provision_virtual_keys(client(calls), build_settings(), "agy_a")
    models = {json.loads(c.content)["key_alias"]: json.loads(c.content)["models"] for c in calls}
    assert models["agy_a:embed"] == ["embed"]
    assert models["agy_a:extract"] == ["extract", "extract-fallback"]


async def test_only_a_hash_of_the_key_is_exposed_for_storage() -> None:
    keys = await provision_virtual_keys(client([]), build_settings(), "agy_a")
    first = keys[0]
    assert first.key_hash == hashlib.sha256(first.key.get_secret_value().encode()).hexdigest()
    assert first.key.get_secret_value() not in repr(first)


async def test_revoke_deletes_by_alias() -> None:
    calls: list[httpx.Request] = []
    await revoke_virtual_keys(client(calls), build_settings(), "agy_a")
    call = calls[0]
    assert call.url.path == "/key/delete"
    assert set(json.loads(call.content)["key_aliases"]) == {key_alias("agy_a", t) for t in Task}


def gateway_without(missing: str, calls: list[httpx.Request], status: int) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        hit = missing in json.loads(request.content)["key_aliases"]
        return httpx.Response(status if hit else 200, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_revoke_also_deletes_a_key_left_from_a_retired_task() -> None:
    calls: list[httpx.Request] = []
    await revoke_virtual_keys(client(calls), build_settings(), "agy_a")
    assert [json.loads(c.content)["key_aliases"] for c in calls[1:]] == [["agy_a:classify"]]


async def test_a_tenant_made_after_the_task_was_retired_still_offboards() -> None:
    calls: list[httpx.Request] = []
    await revoke_virtual_keys(
        gateway_without("agy_a:classify", calls, 400), build_settings(), "agy_a"
    )
    assert len(calls) == 2


async def test_a_gateway_fault_deleting_a_retired_key_is_not_swallowed() -> None:
    with pytest.raises(GatewayError):
        await revoke_virtual_keys(
            gateway_without("agy_a:classify", [], 500), build_settings(), "agy_a"
        )


async def test_provisioning_failure_raises_a_gateway_error() -> None:
    with pytest.raises(GatewayError):
        await provision_virtual_keys(client([], status=500), build_settings(), "agy_a")
