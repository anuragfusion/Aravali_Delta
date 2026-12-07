"""GET /v1/documents (agency, RLS) and GET /v1/admin/documents (service): a read of the document
ledger that never exposes storage keys, hashes or chunk text. Phase G2c."""

from datetime import date
from typing import Any

import pytest
import pytest_asyncio

from core.config.settings import Settings
from tests.g2c_read_helpers import agency, new_chunks, new_document, new_source, read_env, svc

pytestmark = pytest.mark.integration
ITEM_KEYS = {
    "document_id", "source_id", "carrier_id", "revision", "fetched_at", "effective_date",
    "superseded_by", "can_express_decline", "chunk_counts",
}  # fmt: skip


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with read_env(settings, engines) as e:
        yield e


def ids(r: Any) -> list[str]:
    return [i["document_id"] for i in r.json()["items"]]


async def test_a_document_item_has_exactly_the_contract_fields_and_no_storage_detail(
    env: Any,
) -> None:
    w = env["w"]
    source, _ = w.src["a"]
    d = await new_document(
        env["engines"], w.t["a"], source, effective_date=date(2031, 1, 1), can_express_decline=True
    )
    await new_chunks(env["engines"], w.t["a"], source, d, live=2, retired=1, quarantined=1)
    r = await env["http"].get(
        "/v1/documents",
        params={"source_id": str(source)},
        headers=agency(env["settings"], w.t["a"]),
    )
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"items", "next_cursor"}
    (item,) = [i for i in r.json()["items"] if i["document_id"] == str(d)]
    assert set(item) == ITEM_KEYS
    assert item["chunk_counts"] == {"live": 2, "retired": 1, "quarantined": 1}
    assert item["effective_date"] == "2031-01-01" and item["can_express_decline"] is True
    assert (item["source_id"], item["carrier_id"]) == (str(source), str(w.carrier))
    assert item["superseded_by"] is None and item["revision"] == 1
    for banned in ("storage_key", "raw_hash", "content_hash", "test chunk"):
        assert banned not in r.text  # no storage detail, no chunk text


async def test_an_agency_sees_its_own_documents_and_global_never_another_agencys(env: Any) -> None:
    w = env["w"]
    r = await env["http"].get(
        "/v1/documents",
        params={"carrier_id": str(w.carrier), "limit": 200},
        headers=agency(env["settings"], w.t["a"]),
    )
    got = set(ids(r))
    assert str(w.src["a"][1]) in got and str(w.src["g"][1]) in got
    assert str(w.src["b"][1]) not in got


async def test_naming_another_agencys_source_returns_nothing_not_an_error(env: Any) -> None:
    w = env["w"]
    r = await env["http"].get(
        "/v1/documents",
        params={"source_id": str(w.src["b"][0])},
        headers=agency(env["settings"], w.t["a"]),
    )
    assert r.status_code == 200 and r.json() == {"items": [], "next_cursor": None}


async def test_a_superseded_document_names_its_successor(env: Any) -> None:
    w = env["w"]
    source = await new_source(env["engines"], w.t["a"], w.carrier)
    new = await new_document(env["engines"], w.t["a"], source)
    old = await new_document(env["engines"], w.t["a"], source, superseded_by=new)
    r = await env["http"].get(
        "/v1/documents",
        params={"source_id": str(source)},
        headers=agency(env["settings"], w.t["a"]),
    )
    by_id = {i["document_id"]: i for i in r.json()["items"]}
    assert by_id[str(old)]["superseded_by"] == str(new)
    assert by_id[str(new)]["superseded_by"] is None


async def test_a_tenant_named_in_the_request_is_refused_not_ignored(env: Any) -> None:
    w, tok = env["w"], agency(env["settings"], env["w"].t["a"])
    for params, headers in (
        ({"tenant_id": w.t["b"]}, {}),
        ({"tenant_id": w.t["a"]}, {}),
        ({}, {"X-Tenant-Id": w.t["b"]}),
    ):
        r = await env["http"].get("/v1/documents", params=params, headers={**tok, **headers})
        assert r.status_code == 403, (params, headers)


async def test_keyset_pages_cover_every_document_once_in_a_stable_order(env: Any) -> None:
    w = env["w"]
    source = await new_source(env["engines"], w.t["a"], w.carrier)
    made = {str(await new_document(env["engines"], w.t["a"], source)) for _ in range(5)}
    tok = agency(env["settings"], w.t["a"])
    pages: list[list[str]] = []
    cursor = None
    for _ in range(10):
        params: dict[str, Any] = {"source_id": str(source), "limit": 2}
        if cursor:
            params["cursor"] = cursor
        body = (await env["http"].get("/v1/documents", params=params, headers=tok)).json()
        pages.append([i["document_id"] for i in body["items"]])
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert [len(p) for p in pages] == [2, 2, 1]
    flat = [d for p in pages for d in p]
    assert len(flat) == len(set(flat)) and set(flat) == made
    full = await env["http"].get(
        "/v1/documents", params={"source_id": str(source), "limit": 200}, headers=tok
    )
    assert ids(full) == flat  # the same order whatever the page size


async def test_limit_is_bounded_and_a_bad_cursor_is_refused(env: Any) -> None:
    tok = agency(env["settings"], env["w"].t["a"])
    for limit in (0, 201, -1):
        r = await env["http"].get("/v1/documents", params={"limit": limit}, headers=tok)
        assert r.status_code in (400, 422), limit
    r = await env["http"].get("/v1/documents", params={"cursor": "not-a-cursor"}, headers=tok)
    assert r.status_code in (400, 422)
    ok = await env["http"].get("/v1/documents", params={"limit": 200}, headers=tok)
    assert ok.status_code == 200


async def test_the_service_variant_names_a_tenant_and_sees_only_that_tenant(env: Any) -> None:
    w = env["w"]
    r = await env["http"].get(
        f"/v1/admin/tenants/{w.t['a']}/documents",
        params={"carrier_id": str(w.carrier), "limit": 200},
        headers=svc(),
    )
    assert r.status_code == 200, r.text
    got = set(ids(r))
    assert str(w.src["a"][1]) in got and str(w.src["b"][1]) not in got
    assert set(r.json()["items"][0]) == ITEM_KEYS
    assert "storage_key" not in r.text and "raw_hash" not in r.text


async def test_an_agency_token_cannot_reach_the_service_variant(env: Any) -> None:
    w = env["w"]
    for role in ("agency_user", "agency_reviewer"):
        r = await env["http"].get(
            f"/v1/admin/tenants/{w.t['b']}/documents",
            headers=agency(env["settings"], w.t["a"], role=role),
        )
        assert r.status_code == 403, role
    assert (await env["http"].get(f"/v1/admin/tenants/{w.t['b']}/documents")).status_code == 401
