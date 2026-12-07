"""Releasing a halted run is a platform act (invariant 3, 18). NEVER DELETED."""

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.factories import make_tenant
from tests.fakes import service_token
from tests.g2c_release_helpers import GLOBAL, Api, make_api, seed_run

pytestmark = pytest.mark.isolation


@pytest_asyncio.fixture
async def world(engines: Any, settings: Settings) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    runs = {
        "tenant": (tenant, await seed_run(engines, tenant)),
        "global": (GLOBAL, await seed_run(engines, GLOBAL)),
    }
    api = make_api(settings)
    yield api, runs
    await api.aclose()


async def untouched(engines: Any, api: Api, run: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        row = (await s.execute(text("SELECT review_decision, outcome FROM ingestion_runs"
                                    " WHERE run_id = :r"), {"r": run})).one()  # fmt: skip
        n = (await s.execute(text("SELECT count(*) FROM ingestion_runs WHERE release_of = :r"),
                             {"r": run})).scalar_one()  # fmt: skip
    assert tuple(row) == (None, "halted") and n == 0 and api.enqueued.calls == []


@pytest.mark.parametrize("scope", ["tenant", "global"])
@pytest.mark.parametrize("decision", ["approve", "reject"])
@pytest.mark.parametrize(
    "who", ["agency", "agency_reviewer", "agency_user", "service", "service_with_tenant_claim"]
)
async def test_an_agency_token_can_never_release_a_run(
    world: Any, engines: Any, who: str, decision: str, scope: str
) -> None:
    api, runs = world
    tenant, run = runs[scope]
    headers = {
        "agency": lambda: api.agency(tenant, role="agency_user"),
        "agency_reviewer": lambda: api.agency(tenant, role="agency_reviewer", sub="alex"),
        "agency_user": lambda: api.agency(tenant, role="member"),
        "service": api.service,
        "service_with_tenant_claim": lambda: {
            "Authorization": "Bearer " + service_token(tenant_id=tenant)
        },
    }[who]()
    res = await api.decide(run, decision, headers=headers)
    assert res.status_code == 403
    await untouched(engines, api, run)


async def test_a_tenant_named_in_the_body_is_refused_even_for_the_reviewer(
    world: Any, engines: Any
) -> None:
    api, runs = world
    _, run = runs["tenant"]
    res = await api.http.post(
        f"/v1/jobs/{run}/release",
        json={"decision": "approve", "note": "n", "tenant_id": "agy_other"},
        headers=api.reviewer(),
    )
    assert res.status_code in (403, 422)
    await untouched(engines, api, run)
