"""Offboarding a tenant that holds a halted run AND its release run (0027 made `ingestion_runs`
reference itself). The runs are erased in one statement, so the foreign key never blocks the delete."""

from typing import Any

import pytest

from core.config.settings import DbRole
from core.db import plain_session
from core.offboarding import offboard_tenant
from tests.factories import make_tenant
from tests.g2c_release_helpers import q, seed_run
from tests.integration.test_offboarding import ports
from tests.offboarding_helpers import FakeStores

pytestmark = pytest.mark.integration


async def test_offboarding_a_tenant_with_a_halted_run_and_its_release_run_leaves_no_runs(
    engines: Any,
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    halted = await seed_run(engines, t, reviewed=True)
    release = await seed_run(engines, t, outcome="ok", mode="release", release_of=halted)
    assert (await q(engines, "SELECT count(*) FROM ingestion_runs WHERE tenant_id = :t", t=t))[0][
        0
    ] == 2
    await offboard_tenant(engines[DbRole.SERVICE], ports(FakeStores()), t, "ops-1")  # no 23503
    assert (await q(engines, "SELECT count(*) FROM ingestion_runs WHERE tenant_id = :t", t=t))[0][
        0
    ] == 0
    assert (
        await q(engines, "SELECT 1 FROM ingestion_runs WHERE run_id = ANY(:r)", r=[halted, release])
        == []
    )
