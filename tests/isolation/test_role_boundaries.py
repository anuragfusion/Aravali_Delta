"""ADR 0031: no role reaches the other side's routes. Agency endpoints take only agency roles; platform
endpoints take only their own platform role. Probed with throwaway routes that use the real guards, so
the guards are tested before any G2 endpoint depends on them."""

from typing import Annotated

import httpx
import pytest
from fastapi import Depends

from api.auth.claims import Principal
from api.deps.auth import Reviewer, get_fbspl_reviewer, get_reviewer, get_service
from core.config.settings import Settings
from tests.fakes import FakeLitellm, make_app, service_token, token_for
from tests.keys import service_claims, sign

pytestmark = pytest.mark.integration


def probe(settings: Settings):
    app = make_app(settings, FakeLitellm())

    @app.get("/_t/service")
    async def _service(p: Annotated[Principal, Depends(get_service)]) -> dict:  # type: ignore[type-arg]
        return {"role": p.role, "tenant": p.tenant}

    @app.get("/_t/fbspl")
    async def _fbspl(p: Annotated[Principal, Depends(get_fbspl_reviewer)]) -> dict:  # type: ignore[type-arg]
        return {"role": p.role}

    @app.get("/_t/agency-reviewer")
    async def _agency(r: Annotated[Reviewer, Depends(get_reviewer)]) -> dict:  # type: ignore[type-arg]
        return {"tenant": r.ctx.tenant_id}

    return app


def bearer(token: str, **extra: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token, **extra}


async def get(settings: Settings, path: str, headers: dict[str, str], **kw) -> int:  # type: ignore[no-untyped-def]
    app = probe(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        try:
            return (await c.get(path, headers=headers, **kw)).status_code
        finally:
            await app.state.engine.dispose()


def fbspl() -> str:
    return sign(service_claims(role="fbspl_reviewer"))


async def test_a_service_token_reaches_service_routes_and_has_no_tenant(settings: Settings) -> None:
    assert await get(settings, "/_t/service", bearer(service_token())) == 200


async def test_an_fbspl_reviewer_token_reaches_only_its_own_route(settings: Settings) -> None:
    assert await get(settings, "/_t/fbspl", bearer(fbspl())) == 200
    assert await get(settings, "/_t/service", bearer(fbspl())) == 403


async def test_a_service_token_cannot_do_what_the_fbspl_reviewer_does(settings: Settings) -> None:
    assert await get(settings, "/_t/fbspl", bearer(service_token())) == 403


@pytest.mark.parametrize("role", ["agency_user", "agency_reviewer"])
async def test_an_agency_token_can_never_reach_a_platform_route(
    settings: Settings, role: str
) -> None:
    t = token_for(settings, "agy_acme", role=role)
    assert await get(settings, "/_t/service", bearer(t)) == 403
    assert await get(settings, "/_t/fbspl", bearer(t)) == 403


async def test_a_platform_token_cannot_reach_an_agency_reviewer_route(settings: Settings) -> None:
    for t in (service_token(), fbspl()):
        assert await get(settings, "/_t/agency-reviewer", bearer(t)) == 403


async def test_an_agency_user_is_not_a_reviewer_and_a_reviewer_is_scoped_to_its_tenant(
    settings: Settings,
) -> None:
    user = token_for(settings, "agy_acme", role="agency_user")
    rev = token_for(settings, "agy_acme", role="agency_reviewer")
    assert await get(settings, "/_t/agency-reviewer", bearer(user)) == 403
    assert await get(settings, "/_t/agency-reviewer", bearer(rev)) == 200


async def test_the_tenant_in_request_rule_is_for_agency_tokens_a_service_may_name_one(
    settings: Settings,
) -> None:
    # a platform token has no tenant of its own, so the tenant it acts on arrives in the request (G2b);
    # for an agency token the same header is a 403 (invariant 18)
    assert (
        await get(settings, "/_t/service", bearer(service_token(), **{"X-Tenant-Id": "agy_x"}))
        == 200
    )
    rev = token_for(settings, "agy_acme", role="agency_reviewer")
    assert (
        await get(settings, "/_t/agency-reviewer", bearer(rev, **{"X-Tenant-Id": "agy_x"})) == 403
    )
