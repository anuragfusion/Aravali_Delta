"""Invariant 18: the tenant comes only from the validated token, never from the request."""

import httpx
import jwt
import pytest

from core.config.settings import Settings
from tests.fakes import FakeLitellm, make_app, service_token, token_for
from tests.keys import agency_claims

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


async def test_an_hs256_token_is_401_whatever_it_is_signed_with(settings: Settings) -> None:
    # Aravali holds no shared secret and must never accept one: HS256 means "someone can mint"
    forged = jwt.encode(
        agency_claims(), "some-other-secret-0123456789abcd", "HS256", headers={"kid": "test-rsa-1"}
    )
    assert (await call(settings, headers={"Authorization": f"Bearer {forged}"})).status_code == 401


async def test_a_token_signed_by_a_key_the_issuer_never_published_is_401(
    settings: Settings,
) -> None:
    from cryptography.hazmat.primitives.asymmetric import rsa

    rogue = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode(agency_claims(), rogue, "RS256", headers={"kid": "test-rsa-1"})
    assert (await call(settings, headers={"Authorization": f"Bearer {forged}"})).status_code == 401


async def test_an_expired_token_is_401(settings: Settings) -> None:
    assert (await call(settings, headers=bearer(settings, exp=1))).status_code == 401


async def test_a_token_without_expiry_is_401(settings: Settings) -> None:
    assert (await call(settings, headers=bearer(settings, exp=None))).status_code == 401


@pytest.mark.parametrize("over", [{"iss": "https://evil.test"}, {"aud": "someone-else"}])
async def test_a_token_for_another_issuer_or_audience_is_401(
    settings: Settings, over: dict
) -> None:
    assert (await call(settings, headers=bearer(settings, **over))).status_code == 401


async def test_the_none_algorithm_is_refused(settings: Settings) -> None:
    unsigned = jwt.encode(agency_claims(), None, algorithm="none")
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
    assert (await call(settings, headers=bearer(settings, tenant_id=None))).status_code == 403


async def test_a_service_token_is_403_on_an_agency_endpoint(settings: Settings) -> None:
    res = await call(settings, headers={"Authorization": "Bearer " + service_token()})
    assert res.status_code == 403


async def test_a_service_token_that_carries_a_tenant_is_403_at_the_token_check(
    settings: Settings,
) -> None:
    res = await call(
        settings, headers={"Authorization": "Bearer " + service_token(tenant_id="agy_x")}
    )
    assert res.status_code == 403


async def test_an_agency_token_cannot_claim_to_be_the_fbspl_reviewer(settings: Settings) -> None:
    # role and tenant together are refused: such a token could otherwise promote to GLOBAL
    res = await call(settings, headers=bearer(settings, role="fbspl_reviewer"))
    assert res.status_code == 403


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


async def test_without_a_configured_issuer_every_request_is_refused(settings: Settings) -> None:
    c, app = client(settings)
    app.state.settings = settings.model_copy(update={"jwt_issuer": None})
    try:
        res = await c.get(URL, headers={"Authorization": "Bearer anything"})
        assert res.status_code == 503
    finally:
        await c.aclose()
        await app.state.engine.dispose()


async def test_when_the_issuers_keys_cannot_be_fetched_the_api_fails_closed(
    settings: Settings,
) -> None:
    c, app = client(settings)
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    try:
        res = await c.get(URL, headers=bearer(settings))
        assert res.status_code == 503
    finally:
        await c.aclose()
        await app.state.engine.dispose()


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
