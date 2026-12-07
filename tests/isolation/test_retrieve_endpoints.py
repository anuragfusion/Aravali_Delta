"""docs/13: `test_tenant_cannot_read_other_tenant_via_every_endpoint`. Agency A's token never yields
agency B's chunks or B's level-2 appetite, from any read endpoint. Never deleted."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

from core.config.settings import Settings
from tests.fakes import FakeLitellm, make_app, token_for
from tests.integration.test_route import put
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    app = make_app(w.settings, FakeLitellm())
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    yield {"http": http, "w": w, "engines": engines, "settings": w.settings}
    await http.aclose()
    await app.state.engine.dispose()


async def test_tenant_cannot_read_other_tenant_via_every_endpoint(env: Any) -> None:
    w, label = env["w"], f"Fictitious class {uuid4().hex[:8]}"
    theirs = await w.add("b", "agency b private note", axis(0))
    await put(env["engines"], w.t["b"], w.carrier, label=label, appetite="declined")
    tok = {"Authorization": "Bearer " + token_for(env["settings"], w.t["a"])}
    filters = {
        "jurisdictions": ["US-TX"], "carrier_ids": [str(w.carrier)], "class_label": label,
        "lob_codes": ["TEST_LOB"],
    }  # fmt: skip
    r = await env["http"].post(
        "/v1/retrieve", json={"query": "private note", "filters": filters}, headers=tok
    )
    assert str(theirs) not in r.text and "agency b private note" not in r.text
    assert r.json()["resolution"]["lines"][0]["results"][0]["fact"]["verdict"] == "not_established"
    nolob = {**filters, "lob_codes": []}  # no line, and B's rows are not visible to name one
    r2 = await env["http"].post("/v1/retrieve", json={"query": "x", "filters": nolob}, headers=tok)
    res = r2.json()["resolution"]
    assert (res["skipped"], res["lines"]) == (None, [])
    assert [g["code"] for g in res["gaps"]] == ["no_appetite_established"]  # never B's "declines"
    a = await env["http"].get(
        f"/v1/carriers/{w.carrier}/appetite",
        params={"class_label": label, "jurisdiction": "US-TX", "lob": "TEST_LOB"},
        headers=tok,
    )
    assert a.json()["rows"] == []
    assert a.json()["resolution"]["lines"][0]["results"][0]["fact"]["verdict"] == "not_established"


async def test_a_token_for_a_tenant_that_does_not_exist_sees_only_global(env: Any) -> None:
    w = env["w"]
    await w.add("b", "agency b private note", axis(0))
    tok = {"Authorization": "Bearer " + token_for(env["settings"], "agy_nobody")}
    r = await env["http"].post("/v1/retrieve", json={"query": "note"}, headers=tok)
    assert "agency b private note" not in r.text
