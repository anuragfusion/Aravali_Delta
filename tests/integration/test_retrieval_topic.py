"""ADR 0063 (owner, 2026-12-15): with `order="topic"`, a state request is ONE search over the state's
matches and the chunks of guides naming no states, ranked by relevance, every chunk labelled. Invariant 2
unchanged: no chunk gains a state, and a chunk stated for other states only never comes back. Against
real Postgres; text is obviously synthetic."""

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
from tests.integration.test_retrieval_exceptions import excepts
from tests.search_helpers import axis

pytestmark = pytest.mark.integration


async def test_the_union_holds_both_lists_and_never_a_chunk_stated_for_other_states_only(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas roofing appetite", axis(1), jurisdictions=("US-TX",))
    tx_rule = await w.add("g", "TX: no new residential roofing", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    ca_rule = await w.add("g", "CA: no residential roofing", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    silent = await w.add("g", "roofing appetite statement", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    varies = await w.add("g", "roofing appetite varies", axis(0), mode="varies_unspecified", jurisdictions=())  # fmt: skip
    blocked = await w.add("g", "roofing all non-monopolistic", axis(0), mode="all_except", jurisdictions=())  # fmt: skip
    other = await w.add("g", "california roofing appetite", axis(0), jurisdictions=("US-CA",))
    await excepts(engines, tx_rule, "US-TX")
    await excepts(engines, ca_rule, "US-CA")
    probe = w.probe("roofing", axis(0), build_filters(["US-TX"]))
    ctx = TenantContext(w.t["a"])
    matched = set(ids(await search_scopes(deps, ctx, probe, k=10)))
    apart = set(ids(await search_scopes(deps, ctx, replace(probe, reach="unstated"), k=10)))
    union = set(ids(await search_scopes(deps, ctx, replace(probe, reach="union"), k=10)))
    assert union == matched | apart == {texas, tx_rule, ca_rule, silent, varies}
    assert not {blocked, other} & union  # no state carried from one to another (owner's rule 4)


async def test_topic_order_ranks_one_labelled_list_by_relevance(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas guide row", axis(1), jurisdictions=("US-TX",))
    silent = await w.add("g", "roofing row naming no states", axis(7), mode="unknown", jurisdictions=())  # fmt: skip
    embedder = FakeEmbedder([1.0 if i == 7 else 0.0 for i in range(1024)])
    rdeps, ctx = RetrievalDeps(deps.engine, embedder, w.settings), TenantContext(w.t["a"])
    tx = build_filters(["US-TX"])
    topic = await retrieve(rdeps, ctx, SearchRequest("roofing", tx, 5, with_unstated=True, order="topic"), "t1")  # fmt: skip
    assert (
        ids(topic) == [silent, texas] and topic.unstated == ()
    )  # the nearer one first, whatever its label
    assert [h.jurisdiction_match for h in topic.hits] == ["unstated", "stated"]
    assert len(embedder.calls) == 1 and "unstated_search" not in topic.timings_ms  # one search
    today = await retrieve(rdeps, ctx, SearchRequest("roofing", tx, 5, with_unstated=True), "t2")
    assert ids(today) == [texas] and [h.chunk_id for h in today.unstated] == [
        silent
    ]  # default unchanged


async def test_topic_order_without_the_guides_naming_none_is_the_matches_only(
    engines: Any, settings: Settings
) -> None:
    """A territory is outside the reach of "all states" (ADR 0052 decision 3): the caller sends no
    `with_unstated`, and topic order then has nothing to add."""
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas guide row", axis(7), jurisdictions=("US-TX",))
    await w.add("g", "a row naming no states", axis(7), mode="unknown", jurisdictions=())
    rdeps = RetrievalDeps(deps.engine, FakeEmbedder([1.0 if i == 7 else 0.0 for i in range(1024)]), w.settings)  # fmt: skip
    asked = SearchRequest("row", build_filters(["US-TX"]), 5, order="topic")
    assert ids(await retrieve(rdeps, TenantContext(w.t["a"]), asked, "t1")) == [texas]


async def test_another_tenants_chunk_never_comes_back_in_topic_order(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    mine = await w.add("a", "roofing appetite of my agency", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    theirs = await w.add("b", "roofing appetite of another agency", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    theirs_tx = await w.add("b", "texas roofing of another agency", axis(0), jurisdictions=("US-TX",))  # fmt: skip
    probe = replace(w.probe("roofing appetite", axis(0), build_filters(["US-TX"])), reach="union")
    got = set(ids(await search_scopes(deps, TenantContext(w.t["a"]), probe, k=10)))
    assert mine in got and not {theirs, theirs_tx} & got
