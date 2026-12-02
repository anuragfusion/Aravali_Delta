"""Invariant 18: the tenant comes only from the validated token, never from the request."""

import httpx
import jwt
import pytest

from core.config.settings import Settings
from tests.fakes import FakeLitellm, make_app, token_for

pytestmark = pytest.mark.integration

URL = "/v1/tenant/models"


def client(settings: Settings) -> tuple[httpx.AsyncClient, object]:
    app = make_app(settings, FakeLitellm())
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t"), app


async def call(settings: Settings, method: str = "GET", **kw: object) -> httpx.Response:
    c, app = client(settings)
    try:
        return await c.request(method, URL, **kw)  # type: ignore[arg-type]
    finally:
        await c.aclose()
        await app.state.engine.dispose()  # type: ignore[attr-defined]


def bearer(settings: Settings, tenant: str = "agy_authtest", **claims: object) -> dict[str, str]:
    return {"Authorization": "Bearer " + token_for(settings, tenant, **claims)}


async def test_no_token_is_401(settings: Settings) -> None:
    assert (await call(settings)).status_code == 401


@pytest.mark.parametrize("header", ["Basic abc", "Bearer", "Bearer not.a.jwt", "bearer "])
async def test_malformed_credentials_are_401(settings: Settings, header: str) -> None:
    assert (await call(settings, headers={"Authorization": header})).status_code == 401


async def test_a_token_signed_with_another_secret_is_401(settings: Settings) -> None:
    forged = jwt.encode(
        {"tenant_id": "agy_x", "exp": 4102444800}, "some-other-secret-0123456789abcd", "HS256"
    )
    assert (await call(settings, headers={"Authorization": f"Bearer {forged}"})).status_code == 401


async def test_an_expired_token_is_401(settings: Settings) -> None:
    assert (await call(settings, headers=bearer(settings, exp=1))).status_code == 401


async def test_a_token_without_expiry_is_401(settings: Settings) -> None:
    assert settings.jwt_secret is not None
    no_exp = jwt.encode({"tenant_id": "agy_x"}, settings.jwt_secret.get_secret_value(), "HS256")
    assert (await call(settings, headers={"Authorization": f"Bearer {no_exp}"})).status_code == 401


async def test_the_none_algorithm_is_refused(settings: Settings) -> None:
    unsigned = jwt.encode({"tenant_id": "agy_x", "exp": 4102444800}, None, algorithm="none")
    assert (
        await call(settings, headers={"Authorization": f"Bearer {unsigned}"})
    ).status_code == 401


@pytest.mark.parametrize("tenant", ["GLOBAL", "", "agy_", "AGY_X", "agy_a:b", "someone"])
async def test_a_token_without_a_valid_agency_tenant_is_403(
    settings: Settings, tenant: str
) -> None:
    res = await call(settings, headers=bearer(settings, tenant))
    assert res.status_code == 403


async def test_a_token_missing_the_tenant_claim_is_403(settings: Settings) -> None:
    assert settings.jwt_secret is not None
    bare = jwt.encode({"exp": 4102444800}, settings.jwt_secret.get_secret_value(), "HS256")
    assert (await call(settings, headers={"Authorization": f"Bearer {bare}"})).status_code == 403


async def test_a_tenant_in_the_query_is_403_not_ignored(settings: Settings) -> None:
    res = await call(settings, params={"tenant_id": "agy_other"}, headers=bearer(settings))
    assert res.status_code == 403


@pytest.mark.parametrize("name", ["X-Tenant-Id", "x-tenant", "Tenant"])
async def test_a_tenant_header_is_403(settings: Settings, name: str) -> None:
    res = await call(settings, headers=bearer(settings) | {name: "agy_other"})
    assert res.status_code == 403


async def test_a_tenant_in_the_json_body_is_403(settings: Settings) -> None:
    body = {
        "task": "extract",
        "catalog_id": "x",
        "label": "l",
        "api_key": "k" * 20,
        "tenant_id": "agy_other",
    }
    res = await call(settings, "POST", json=body, headers=bearer(settings))
    assert res.status_code == 403


async def test_a_tenant_in_a_nested_object_is_403(settings: Settings) -> None:
    body = {"task": "extract", "extra": {"deep": [{"tenant_id": "agy_other"}]}}
    res = await call(settings, "POST", json=body, headers=bearer(settings))
    assert res.status_code == 403


async def test_a_body_too_large_to_scan_is_refused_not_skipped(settings: Settings) -> None:
    body = {"label": "x" * (70 * 1024), "tenant_id": "agy_other"}
    res = await call(settings, "POST", json=body, headers=bearer(settings))
    assert res.status_code == 413


async def test_a_non_json_body_is_refused(settings: Settings) -> None:
    res = await call(
        settings,
        "POST",
        content=b"tenant_id=agy_other",
        headers=bearer(settings) | {"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert res.status_code == 415


async def test_without_a_configured_secret_every_request_is_refused(settings: Settings) -> None:
    unconfigured = settings.model_copy(update={"jwt_secret": None})
    res = await call(unconfigured, headers={"Authorization": "Bearer anything"})
    assert res.status_code == 503


async def test_an_empty_secret_counts_as_unconfigured(settings: Settings) -> None:
    from pydantic import SecretStr

    res = await call(
        settings.model_copy(update={"jwt_secret": SecretStr("")}),
        headers={"Authorization": "Bearer x"},
    )
    assert res.status_code == 503


async def test_health_stays_open(settings: Settings) -> None:
    c, app = client(settings)
    try:
        assert (await c.get("/healthz")).status_code == 200
    finally:
        await c.aclose()
        await app.state.engine.dispose()  # type: ignore[attr-defined]


async def test_the_ui_is_served_without_a_token(settings: Settings) -> None:
    c, app = client(settings)
    try:
        res = await c.get("/ui/")
        assert res.status_code == 200 and "Model settings" in res.text
    finally:
        await c.aclose()
        await app.state.engine.dispose()  # type: ignore[attr-defined]
