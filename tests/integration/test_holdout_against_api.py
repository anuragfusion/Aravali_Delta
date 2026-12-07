"""The holdout harness's request and grading against the real /v1/retrieve (in process, fake gateway):
an unknown carrier and class is asked and comes back abstained; a row with no filters is NOT ASKED.
Fictitious names only."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

from core.config.settings import Settings
from tests.fakes import FakeLitellm, make_app, token_for
from tests.probe.run_holdout import HoldoutRow, _ask
from tests.search_helpers import World

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def http(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    app = make_app(w.settings, FakeLitellm())
    headers = {"Authorization": "Bearer " + token_for(w.settings, w.t["a"])}
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t", headers=headers
    )
    yield client
    await client.aclose()
    await app.state.engine.dispose()


def row(**f: Any) -> HoldoutRow:
    base = dict(row_id="1", question="does it write this", expected="Not established",
                kind="abstain", carrier=None, states=(), lobs=(), class_label=None)  # fmt: skip
    return HoldoutRow(**{**base, **f})


async def test_an_unknown_carrier_and_class_is_asked_and_abstained(http: Any) -> None:
    r = row(carrier="carrier-unknown", states=("US-WY",), lobs=("GL",),
            class_label=f"Fictitious class {uuid4().hex[:8]}")  # fmt: skip
    out = await _ask(http, r, uuid4())
    assert out.kind == "abstained", out


async def test_a_row_with_no_filters_is_not_asked_never_abstained(http: Any) -> None:
    out = await _ask(http, row(), None)
    assert out.kind == "not_asked", out


async def test_a_row_with_no_carrier_goes_to_discovery_and_abstains(http: Any) -> None:
    r = row(states=("US-WY",), lobs=("GL",), class_label=f"Fictitious class {uuid4().hex[:8]}")
    out = await _ask(http, r, None)
    assert out.kind == "abstained" and out.verdicts == ("no_carriers",), out
