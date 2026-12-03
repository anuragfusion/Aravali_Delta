"""The gateway picks a tenant's own model deterministically and fails closed (ADR 0011)."""

import json
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from core.config.tasks import Task
from core.llm.client import LlmGateway
from core.llm.errors import GatewayError
from core.models.context import CallScope
from tests.conftest import build_settings

pytestmark = pytest.mark.unit

TRACE = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


class Out(BaseModel):
    v: str = "x"


def gateway(resolver: Any, sent: list[dict[str, Any]]) -> LlmGateway:
    def handler(req: httpx.Request) -> httpx.Response:
        sent.append(json.loads(req.content))
        body = {
            "model": "m",
            "choices": [{"message": {"content": '{"v": "x"}'}}],
            "data": [{"embedding": [0.0, 0.0, 0.0]}],
            "results": [{"index": 0, "relevance_score": 0.5}],
            "usage": {},
        }
        return httpx.Response(200, json=body)

    async def sink(_: Any) -> None: ...

    return LlmGateway(
        build_settings(embed_dim=3),
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        sink,
        resolver,
    )


def owning(alias: str | None) -> Any:
    calls: list[tuple[str, Task]] = []

    async def resolve(tenant_id: str, task: Task) -> str | None:
        calls.append((tenant_id, task))
        return alias

    resolve.calls = calls  # type: ignore[attr-defined]
    return resolve


@pytest.mark.parametrize("task", ["extract", "classify"])
async def test_a_tenants_own_alias_is_used_for_extract_and_classify(task: str) -> None:
    sent: list[dict[str, Any]] = []
    gw = gateway(owning("agy_a-x-1"), sent)
    call = gw.llm_extract if task == "extract" else gw.llm_classify
    await call("sys", "text", Out, CallScope("agy_a", TRACE))
    assert sent[0]["model"] == "agy_a-x-1"


async def test_no_row_means_the_default_alias() -> None:
    sent: list[dict[str, Any]] = []
    await gateway(owning(None), sent).llm_extract("s", "t", Out, CallScope("agy_a", TRACE))
    assert sent[0]["model"] == "extract"


async def test_the_resolver_is_asked_for_this_tenant_and_task_only() -> None:
    sent: list[dict[str, Any]] = []
    resolver = owning(None)
    await gateway(resolver, sent).llm_classify("s", "t", Out, CallScope("agy_b", TRACE))
    assert resolver.calls == [("agy_b", Task.CLASSIFY)]


async def test_embed_and_rerank_never_consult_the_resolver() -> None:
    sent: list[dict[str, Any]] = []
    resolver = owning("agy_a-evil-1")
    gw = gateway(resolver, sent)
    await gw.llm_embed(["a"], CallScope("agy_a", TRACE))
    await gw.llm_rerank("q", ["a"], CallScope("agy_a", TRACE), 1)
    assert [s["model"] for s in sent] == ["embed", "rerank"] and resolver.calls == []


async def test_global_scope_never_resolves_a_tenant_model() -> None:
    sent: list[dict[str, Any]] = []
    resolver = owning("agy_a-x-1")
    await gateway(resolver, sent).llm_extract("s", "t", Out, CallScope("GLOBAL", TRACE))
    assert sent[0]["model"] == "extract" and resolver.calls == []


async def test_a_lookup_failure_fails_closed_instead_of_using_our_model() -> None:
    sent: list[dict[str, Any]] = []

    async def broken(tenant_id: str, task: Task) -> str | None:
        raise RuntimeError("db down")

    with pytest.raises(GatewayError, match="lookup failed"):
        await gateway(broken, sent).llm_extract("s", "t", Out, CallScope("agy_a", TRACE))
    assert sent == []  # nothing was sent anywhere


async def test_without_a_resolver_behaviour_is_unchanged() -> None:
    sent: list[dict[str, Any]] = []
    await gateway(None, sent).llm_extract("s", "t", Out, CallScope("agy_a", TRACE))
    assert sent[0]["model"] == "extract"
