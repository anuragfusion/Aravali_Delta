"""docs/13: the Phase G2c read endpoints (documents, jobs, changes). An agency never reads another
agency's documents or changes, never names a tenant (invariant 18), and never reaches the
service-only routes (jobs are crawl health; /v1/admin/* may name any tenant). Never deleted."""

from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio

from api.deps.auth import get_service
from core.config.settings import Settings
from tests.fakes import service_token
from tests.g2c_read_helpers import T1, T2, agency, bearer, fresh_label, make_change, read_env, svc
from tests.route_walk import all_routes, depends_on

pytestmark = pytest.mark.integration
SERVICE_ONLY = [
    "/v1/jobs",
    f"/v1/jobs/{uuid4()}",
    "/v1/admin/tenants/{tenant}/documents",
    "/v1/admin/tenants/{tenant}/changes",
]
AGENCY_ROUTES = ["/v1/documents", "/v1/changes"]


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with read_env(settings, engines) as e:
        yield e


def _who(env: Any) -> dict[str, dict[str, str] | None]:
    a, st = env["w"].t["a"], env["settings"]
    return {
        "agency": agency(st, a),
        "agency_reviewer": agency(st, a, role="agency_reviewer"),
        "fbspl_reviewer": bearer(service_token(role="fbspl_reviewer")),
        "none": None,
    }


async def test_tenant_cannot_read_other_tenant_via_documents_and_changes(env: Any) -> None:
    w, label = env["w"], fresh_label()
    await make_change(env, "b", label=label, before=None, after="declined", at=T2)
    b_doc, b_source = str(w.src["b"][1]), str(w.src["b"][0])
    tok = agency(env["settings"], w.t["a"])
    http, since = env["http"], {"since": T1.isoformat()}
    docs = await http.get("/v1/documents", params={"limit": 200}, headers=tok)
    named = await http.get("/v1/documents", params={"source_id": b_source}, headers=tok)
    changes = await http.get("/v1/changes", params=since, headers=tok)
    for r in (docs, named, changes):
        assert r.status_code == 200
        assert b_doc not in r.text and b_source not in r.text and label not in r.text
    assert named.json()["items"] == []


async def test_a_tenant_named_in_query_or_header_is_a_403_on_every_agency_read(env: Any) -> None:
    w = env["w"]
    tok = agency(env["settings"], w.t["a"])
    since = {"since": T1.isoformat()}
    for path in AGENCY_ROUTES:
        for tenant in (w.t["b"], w.t["a"], "GLOBAL"):
            r = await env["http"].get(path, params={**since, "tenant_id": tenant}, headers=tok)
            assert r.status_code == 403, (path, tenant)
        r = await env["http"].get(path, params=since, headers={**tok, "X-Tenant-Id": w.t["b"]})
        assert r.status_code == 403, path


async def test_no_agency_or_reviewer_token_can_reach_jobs_or_the_admin_routes(env: Any) -> None:
    for who, headers in _who(env).items():
        for path in SERVICE_ONLY:
            r = await env["http"].get(
                path.format(tenant=env["w"].t["b"]), params={"since": T1.isoformat()},
                headers=headers or {},
            )  # fmt: skip
            assert r.status_code == (401 if headers is None else 403), (who, path, r.text)


async def test_a_service_token_is_refused_by_the_agency_read_routes(env: Any) -> None:
    for path in AGENCY_ROUTES:
        r = await env["http"].get(path, params={"since": T1.isoformat()}, headers=svc())
        assert r.status_code == 403, path


async def test_the_agency_read_routes_need_a_token(env: Any) -> None:
    for path in AGENCY_ROUTES:
        r = await env["http"].get(path, params={"since": T1.isoformat()})
        assert r.status_code == 401, path


def test_every_route_under_admin_and_jobs_depends_on_get_service(env: Any) -> None:
    # the release route sits under /v1/jobs too but belongs to the fbspl_reviewer (test_release_isolation)
    routes = [
        (path, r)
        for path, r in all_routes(env["app"].routes)
        if path.startswith(("/v1/admin", "/v1/jobs")) and not path.endswith("/release")
    ]
    paths = {path for path, _ in routes}
    assert {
        "/v1/jobs",
        "/v1/jobs/{run_id}",
        "/v1/admin/tenants/{tenant_id}/documents",
        "/v1/admin/tenants/{tenant_id}/changes",
    } <= paths
    for path, r in routes:
        assert depends_on(r, get_service), (path, r.methods)


async def test_the_service_tenant_filter_is_a_path_segment_and_no_agency_route_accepts_one(
    env: Any,
) -> None:
    paths = env["app"].openapi()["paths"]
    routes = dict(all_routes(env["app"].routes))

    def where(path: str) -> dict[str, str]:  # parameter name -> "query" | "path" | "header"
        return {p["name"]: p["in"] for p in paths[path]["get"].get("parameters", [])}

    for path in ("/v1/documents", "/v1/changes"):
        assert "tenant_id" not in where(path) and "requestBody" not in paths[path]["get"], path
    for path in (
        "/v1/admin/tenants/{tenant_id}/documents",
        "/v1/admin/tenants/{tenant_id}/changes",
    ):
        assert where(path)["tenant_id"] == "path", path
        assert list(where(path).values()).count("path") == 1
        assert depends_on(routes[path], get_service), path
    for path in ("/v1/admin/documents", "/v1/admin/changes"):
        assert path not in paths  # the query-string form is gone
    a = env["w"].t["a"]
    r = await env["http"].get(
        f"/v1/admin/tenants/{env['w'].t['b']}/documents", headers=agency(env["settings"], a)
    )
    assert r.status_code in (401, 403)
