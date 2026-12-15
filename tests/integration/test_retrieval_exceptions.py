"""ADR 0055 (accepted 2026-12-14): a chunk whose exclusions name the requested state comes back for that
state, among the matches, labelled "excluded"; never in `unstated_chunks`. One that excludes other states
only stays apart, labelled "not_in_exclusion_list" (owner's rule 2). Invariant 2 unchanged: no chunk gains
inclusions. Against real Postgres; text is obviously synthetic."""

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.models.context import TenantContext
from core.models.search import SearchRequest
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps, search_scopes
from core.retrieval.search import retrieve
from tests.integration.test_retrieval import FakeEmbedder, ids, world
from tests.search_helpers import axis

pytestmark = pytest.mark.integration


async def excepts(engines: Any, chunk: UUID, *states: str) -> None:
    """The tagger's exclusions, on the ledger row and on its vector row (written from the ledger)."""
    async with plain_session(engines[DbRole.OWNER]) as s:
        for table in ("chunk_ledger", "vector_store"):
            await s.execute(
                text(f"UPDATE {table} SET jurisdiction_exclusions = CAST(:e AS text[]) WHERE chunk_id = :c"),
                {"e": list(states), "c": chunk},
            )  # fmt: skip


async def test_a_chunk_excepting_the_state_is_a_match_and_not_unstated(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas roofing appetite", axis(1), jurisdictions=("US-TX",))
    tx_rule = await w.add("g", "TX: no new residential roofing", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    ca_rule = await w.add("g", "CA: no residential roofing", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    silent = await w.add("g", "roofing appetite statement", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    await excepts(engines, tx_rule, "US-AZ", "US-TX")
    await excepts(engines, ca_rule, "US-CA")
    probe = w.probe("roofing", axis(0), build_filters(["US-TX"]))
    ctx = TenantContext(w.t["a"])
    matched = set(ids(await search_scopes(deps, ctx, probe, k=10)))
    apart = set(ids(await search_scopes(deps, ctx, replace(probe, reach="unstated"), k=10)))
    assert matched == {texas, tx_rule}  # it names Texas: among the Texas results
    assert apart == {ca_rule, silent}  # not twice; a rule about California is still unstated for TX


async def test_retrieve_labels_how_each_chunk_meets_the_state(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas roofing row", axis(7), jurisdictions=("US-TX",))
    tx_rule = await w.add("g", "TX: no new roofing", axis(7), mode="unknown", jurisdictions=())
    ca_rule = await w.add("g", "CA: no roofing", axis(7), mode="unknown", jurisdictions=())
    silent = await w.add("g", "a roofing row", axis(7), mode="unknown", jurisdictions=())
    await excepts(engines, tx_rule, "US-TX")
    await excepts(engines, ca_rule, "US-CA")
    embedder = FakeEmbedder([1.0 if i == 7 else 0.0 for i in range(1024)])
    rdeps, ctx = RetrievalDeps(deps.engine, embedder, w.settings), TenantContext(w.t["a"])
    asked = SearchRequest("roofing", build_filters(["US-TX"]), k=5, with_unstated=True)
    result = await retrieve(rdeps, ctx, asked, "trace-1")
    label = {h.chunk_id: h.jurisdiction_match for h in (*result.hits, *result.unstated)}
    assert label == {
        texas: "stated", tx_rule: "excluded", ca_rule: "not_in_exclusion_list", silent: "unstated"
    }  # fmt: skip
    plain = await retrieve(rdeps, ctx, SearchRequest("roofing", k=5), "t2")
    assert {h.jurisdiction_match for h in plain.hits} == {None}  # no state asked: nothing to meet


async def test_an_exception_never_widens_scope_to_another_tenant(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    theirs = await w.add("b", "TX: no roofing for this agency", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    await excepts(engines, theirs, "US-TX")
    probe = w.probe("roofing", axis(0), build_filters(["US-TX"]))
    got = set(ids(await search_scopes(deps, TenantContext(w.t["a"]), probe, k=10)))
    assert theirs not in got
