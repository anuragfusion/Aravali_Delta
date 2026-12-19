"""ADR 0059 and tenant isolation: the list of text of unknown state is GLOBAL only. Never deleted."""

from typing import Any

import httpx
import pytest

from core.config.settings import Settings
from tests.fakes import FakeLitellm, make_app, token_for
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration


async def test_no_agencys_private_text_is_ever_in_the_unconfirmed_list(
    settings: Settings, engines: Any
) -> None:
    """Another agency's never, and not the caller's own either: the owner left tier 2 out (ADR 0059)."""
    w = await World(engines, settings).build()
    for who in ("a", "b"):
        await w.add(who, f"private note of {who}", axis(0), mode="unknown", jurisdictions=())
    shared = await w.add("g", "public guide", axis(0), mode="unknown", jurisdictions=())
    app = make_app(w.settings, FakeLitellm())
    tok = {"Authorization": "Bearer " + token_for(w.settings, w.t["a"])}
    body = {"query": "private note", "filters": {"jurisdictions": ["US-TX"]}, "include_unconfirmed": True}  # fmt: skip
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as http:
        r = await http.post("/v1/retrieve", json=body, headers=tok)
    await app.state.engine.dispose()
    assert [c["chunk_id"] for c in r.json()["unconfirmed_chunks"]] == [str(shared)]
    assert "private note of" not in r.text
