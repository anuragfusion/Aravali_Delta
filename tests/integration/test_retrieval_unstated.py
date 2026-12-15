"""ADR 0052: a state request also returns the chunks whose guide names no states, apart and never a
match (invariant 2 unchanged), against real Postgres. Text is obviously synthetic."""

from dataclasses import replace
from typing import Any

import pytest

from core.config.settings import Settings
from core.models.context import TenantContext
from core.models.search import SearchRequest
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps, search_scopes
from core.retrieval.search import retrieve
from tests.integration.test_retrieval import FakeEmbedder, ids, world
from tests.search_helpers import axis

pytestmark = pytest.mark.integration


async def test_a_state_request_returns_the_unstated_chunks_apart_and_never_as_a_match(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas roofing appetite", axis(1), jurisdictions=("US-TX",))
    unknown = await w.add("g", "roofing appetite statement", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    varies = await w.add("g", "roofing appetite varies", axis(0), mode="varies_unspecified", jurisdictions=())  # fmt: skip
    blocked = await w.add("g", "roofing all non-monopolistic", axis(0), mode="all_except", jurisdictions=())  # fmt: skip
    other = await w.add("g", "california roofing appetite", axis(0), jurisdictions=("US-CA",))
    probe = w.probe("texas roofing appetite", axis(0), build_filters(["US-TX"]))
    ctx = TenantContext(w.t["a"])
    matched = await search_scopes(deps, ctx, probe, k=10)
    apart = await search_scopes(deps, ctx, replace(probe, reach="unstated"), k=10)
    assert ids(matched) == [texas]  # the state filter is unchanged (invariant 2)
    assert set(ids(apart)) == {
        unknown,
        varies,
    }  # a blocked expansion is not unstated; CA is a state
    assert not {texas, blocked, other} & set(ids(apart))


async def test_another_tenants_unstated_chunk_never_comes_back(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    mine = await w.add("a", "roofing appetite of my agency", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    theirs = await w.add("b", "roofing appetite of another agency", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    probe = replace(
        w.probe("roofing appetite", axis(0), build_filters(["US-TX"])), reach="unstated"
    )
    got = set(ids(await search_scopes(deps, TenantContext(w.t["a"]), probe, k=10)))
    assert mine in got and theirs not in got


async def test_retrieve_asks_for_the_unstated_chunks_only_with_a_state_and_embeds_once(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas roofing row", axis(7), jurisdictions=("US-TX",))
    silent = await w.add("g", "a roofing row", axis(7), mode="unknown", jurisdictions=())
    embedder = FakeEmbedder([1.0 if i == 7 else 0.0 for i in range(1024)])
    rdeps, ctx = RetrievalDeps(deps.engine, embedder, w.settings), TenantContext(w.t["a"])
    asked = SearchRequest("roofing", build_filters(["US-TX"]), k=3, with_unstated=True)
    result = await retrieve(rdeps, ctx, asked, "trace-1")
    assert ids(result) == [texas] and [h.chunk_id for h in result.unstated] == [silent]
    assert len(embedder.calls) == 1 and "unstated_search" in result.timings_ms
    plain = await retrieve(
        rdeps, ctx, SearchRequest("roofing", build_filters(["US-TX"]), k=3), "t2"
    )
    assert plain.unstated == ()  # not asked: today's result, unchanged
