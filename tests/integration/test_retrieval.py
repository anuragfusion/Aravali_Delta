"""Phase E1: search over chunks, against real Postgres. Vectors are controlled, so each test says
exactly why a chunk should rank where it does. Text is obviously synthetic."""

from datetime import UTC, datetime
from typing import Any

import pytest

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.models.context import TenantContext
from core.models.search import Filters
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps, search_scopes
from tests.search_helpers import World, axis, vec

pytestmark = pytest.mark.integration


async def world(engines: Any, settings: Settings) -> tuple[World, RetrievalDeps]:
    w = await World(engines, settings).build()
    return w, RetrievalDeps(engines[DbRole.API], None, w.settings)


def ids(result: Any) -> list[Any]:
    return [h.chunk_id for h in result.hits]


async def test_the_same_query_under_two_tenants_gives_identical_global_chunks_and_no_crossover(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    shared = [await w.add("g", f"global guide row {i}", axis(i)) for i in range(4)]
    mine = await w.add("a", "agency a private note", axis(10))
    theirs = await w.add("b", "agency b private note", axis(11))
    probe = w.probe("guide row", vec({i: 1.0 for i in range(12)}))
    a = await search_scopes(deps, TenantContext(w.t["a"]), probe, k=20)
    b = await search_scopes(deps, TenantContext(w.t["b"]), probe, k=20)
    assert {h.chunk_id for h in a.hits if h.scope == "global"} == set(shared)
    assert {h.chunk_id for h in a.hits if h.scope == "global"} == {
        h.chunk_id for h in b.hits if h.scope == "global"
    }
    assert mine in ids(a) and theirs not in ids(a)
    assert theirs in ids(b) and mine not in ids(b)  # zero crossover, in either direction


async def test_without_global_only_the_tenants_own_chunks_come_back(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    await w.add("g", "global guide row", axis(0))
    mine = await w.add("a", "agency note", axis(1))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("note", axis(1)), k=5, include_global=False
    )
    assert ids(result) == [mine]


async def test_an_exact_class_code_hits_at_rank_one(engines: Any, settings: Settings) -> None:
    w, deps = await world(engines, settings)
    target = await w.add(
        "g", "NAICS 238160 roofing contractors", axis(5), class_codes=("NAICS:238160",)
    )
    for i, code in enumerate(("238220", "238290", "238910", "238990"), start=6):
        await w.add("g", f"NAICS {code} other trade contractors", axis(i))
    # the dense arm cannot tell them apart (the query sits between all of them): lexical decides
    probe = w.probe("NAICS 238160", vec({i: 1.0 for i in range(5, 10)}))
    result = await search_scopes(deps, TenantContext(w.t["a"]), probe, k=5)
    assert result.hits[0].chunk_id == target and result.hits[0].lexical_rank == 1


async def test_a_paraphrase_that_shares_no_word_finds_its_chunk_in_the_top_five(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    target = await w.add("g", "we decline habitational exposures", axis(40))
    for i in range(30):
        await w.add("g", f"unrelated appetite statement {i}", axis(100 + i))
    probe = w.probe(
        "will not insure apartment buildings", vec({40: 0.9, 41: 0.1})
    )  # no shared word
    result = await search_scopes(deps, TenantContext(w.t["a"]), probe, k=5)
    assert target in ids(result)[:5] and result.hits[0].lexical_rank is None


async def test_an_unknown_jurisdiction_chunk_never_satisfies_a_state_filter(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    texas = await w.add("g", "texas roofing appetite", axis(1), jurisdictions=("US-TX",))
    # every other chunk is a BETTER match for the query than the Texas one, and none may be returned
    unknown = await w.add(
        "g", "texas roofing appetite statement", axis(0), mode="unknown", jurisdictions=()
    )
    varies = await w.add(
        "g", "texas roofing appetite varies", axis(0), mode="varies_unspecified", jurisdictions=()
    )
    blocked = await w.add(
        "g",
        "texas roofing appetite all non-monopolistic",
        axis(0),
        mode="all_except",
        jurisdictions=(),
    )
    other = await w.add("g", "california roofing appetite", axis(0), jurisdictions=("US-CA",))
    probe = w.probe("texas roofing appetite", axis(0), build_filters(["US-TX"]))
    result = await search_scopes(deps, TenantContext(w.t["a"]), probe, k=10)
    assert ids(result) == [texas]
    assert not {unknown, varies, blocked, other} & set(ids(result))
    open_probe = w.probe("texas roofing appetite", axis(0))  # no filter: all of them are findable
    assert {unknown, varies, blocked, other, texas} <= set(
        ids(await search_scopes(deps, TenantContext(w.t["a"]), open_probe, k=10))
    )


async def test_carrier_and_class_code_filters_restrict_inside_the_query(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    with_code = await w.add("g", "roofing row", axis(1), class_codes=("NAICS:238160",))
    await w.add("g", "roofing row two", axis(1), class_codes=("SIC:1761",))
    no_carrier = await w.add(
        "g", "roofing row three", axis(1), class_codes=("NAICS:238160",), carrier=False
    )
    both = build_filters(carrier_ids=[w.carrier], class_codes=["NAICS:238160"])  # type: ignore[list-item]
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("roofing row", axis(1), both), k=10
    )
    assert ids(result) == [with_code] and no_carrier not in ids(result)


async def test_every_hit_carries_its_citation_and_the_ledgers_text(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    chunk = await w.add("g", "Roofing - GL: Preferred.", axis(2), page=7)
    result = await search_scopes(deps, TenantContext(w.t["a"]), w.probe("roofing", axis(2)), k=3)
    (hit,) = result.hits
    assert hit.chunk_id == chunk and hit.text == "Roofing - GL: Preferred." and hit.page_start == 7
    assert hit.source_id == w.src["g"][0] and hit.document_id == w.src["g"][1]
    assert hit.authority_type == "carrier_published" and hit.scope == "global"


async def test_the_ledger_reread_never_serves_a_chunk_that_is_not_live(
    engines: Any, settings: Settings
) -> None:
    """A cache keeps ids; text and liveness come from the ledger (docs/06). The database already
    forbids a vector outliving its chunk (0016), so this is the second line, tested directly."""
    from core.db import tenant_session
    from core.db.repositories import search
    from tests.factories import make_chunk

    w, _ = await world(engines, settings)
    live = await w.add("g", "live row", axis(3))
    source, doc = w.src["g"]
    async with plain_session(engines[DbRole.SERVICE]) as s:
        retired = await make_chunk(
            s, "GLOBAL", source, doc, state="retired", retired_at=datetime.now(UTC)
        )
    async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
        got = await search.fetch_chunks(s, [live, retired])
    assert set(got) == {live}


async def test_per_stage_latency_is_recorded_for_both_scopes(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    await w.add("g", "a row", axis(1))
    result = await search_scopes(deps, TenantContext(w.t["a"]), w.probe("row", axis(1)), k=3)
    for stage in ("dense", "lexical", "fuse"):
        for scope in ("GLOBAL", w.t["a"]):
            assert result.timings_ms[f"{stage}.{scope}"] >= 0
    assert result.timings_ms["search"] >= 0 and result.timings_ms["fetch"] >= 0


async def test_a_query_that_is_only_stop_words_still_returns_the_dense_results(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    chunk = await w.add("g", "a row", axis(1))
    result = await search_scopes(deps, TenantContext(w.t["a"]), w.probe("the of and", axis(1)), k=3)
    assert ids(result) == [chunk] and result.hits[0].lexical_rank is None


async def test_the_filters_are_the_resolved_codes_never_free_text() -> None:
    assert Filters().jurisdictions == () and Filters(("US-TX",)).jurisdictions == ("US-TX",)


class FakeEmbedder:
    def __init__(self, vector: list[float]) -> None:
        self.vector, self.calls = vector, []  # type: ignore[var-annotated]

    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]:
        self.calls.append((texts, scope))
        return [self.vector]


async def test_retrieve_embeds_the_query_once_and_records_the_embed_stage(
    engines: Any, settings: Settings
) -> None:
    from core.models.search import SearchRequest
    from core.retrieval.search import retrieve

    w, deps = await world(engines, settings)
    target = await w.add("g", "a roofing row", axis(7))
    embedder = FakeEmbedder([1.0 if i == 7 else 0.0 for i in range(1024)])
    result = await retrieve(
        RetrievalDeps(deps.engine, embedder, w.settings),
        TenantContext(w.t["a"]), SearchRequest("roofing", k=3), "trace-1",
    )  # fmt: skip
    assert ids(result) == [target] and len(embedder.calls) == 1
    texts, scope = embedder.calls[0]
    assert texts == ["roofing"] and (scope.tenant_id, scope.trace_id) == (w.t["a"], "trace-1")
    assert result.timings_ms["embed"] >= 0


async def test_retrieval_never_reaches_a_generative_model(engines: Any, settings: Settings) -> None:
    """The only thing retrieval may call on the gateway is `llm_embed` (and a reranker, later)."""
    import inspect
    from pathlib import Path

    import core.retrieval as pkg

    src = "".join(p.read_text() for p in Path(inspect.getfile(pkg)).parent.glob("*.py"))
    for forbidden in ("llm_extract", "llm_classify", "chat/completions"):
        assert forbidden not in src


async def test_every_hit_says_licence_and_appointment_were_not_evaluated(
    engines: Any, settings: Settings
) -> None:
    """Invariant 13: appetite is not placement, and a hit must not be silent about it."""
    w, deps = await world(engines, settings)
    await w.add("g", "global guide row", axis(0))
    await w.add("a", "agency note", axis(1))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("note", vec({0: 1.0, 1: 1.0})), k=5
    )
    assert result.hits
    assert {(h.licence_status, h.appointment_status) for h in result.hits} == {
        ("not_evaluated", "not_evaluated")
    }


# Level-2 gets reserved slots (k * level2_reserve_fraction), not unbounded inclusion: the carrier's email
# must not be cut by score, and the published baseline must not disappear (ADR 0029).


async def test_a_level2_chunk_is_never_cut_by_score_against_published_chunks(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    for i in range(8):
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i}))
    email = await w.add("a", "zzz private note", axis(40))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=4
    )
    assert email in ids(result)
    assert [h.scope for h in result.hits].count("global") == 3  # the baseline is still there


async def test_more_level2_hits_than_the_reserve_keep_the_best_by_score_and_leave_a_baseline(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    for i in range(6):
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i}))
    # six level-2 chunks, best first: only k/2 = 2 slots are reserved for them
    mine = [
        await w.add("a", f"guide row note {i}", vec({0: 1.0, 30 + i: 0.3 * i})) for i in range(6)
    ]
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=4
    )
    own = [h.chunk_id for h in result.hits if h.scope == "tenant"]
    assert own == mine[:2]  # the top two by score among level-2
    assert [h.scope for h in result.hits].count("global") == 2  # a published baseline survives


async def test_unused_level2_slots_go_to_published_rows(engines: Any, settings: Settings) -> None:
    w, deps = await world(engines, settings)
    for i in range(6):
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i}))
    await w.add("a", "zzz private note", axis(40))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=4
    )
    assert len(result.hits) == 4
    assert [h.scope for h in result.hits].count("tenant") == 1  # 1 used of 2 reserved


async def test_spare_slots_with_no_published_rows_go_to_more_level2(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    mine = [await w.add("a", f"agency note {i}", axis(40 + i)) for i in range(4)]
    result = await search_scopes(deps, TenantContext(w.t["a"]), w.probe("note", axis(40)), k=4)
    assert set(ids(result)) == set(mine)  # nothing is wasted


async def test_published_rows_are_still_cut_by_score(engines: Any, settings: Settings) -> None:
    w, deps = await world(engines, settings)
    rows = [
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i})) for i in range(6)
    ]
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=3
    )
    assert ids(result) == rows[:3]


async def test_another_agencys_level2_chunk_is_never_pulled_in(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    await w.add("g", "global guide row", vec({0: 1.0}))
    theirs = await w.add("b", "zzz their note", axis(40))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=3
    )
    assert theirs not in ids(result)


async def test_at_k_1_a_level2_chunk_takes_the_only_slot(engines: Any, settings: Settings) -> None:
    # Resolution must see the higher-authority source: a published row in the only slot would make the
    # answer wrong, not partial (ADR 0029). The reserve is at least one slot whenever level-2 matched.
    w, deps = await world(engines, settings)
    for i in range(4):
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i}))
    email = await w.add("a", "zzz private note", axis(40))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=1
    )
    assert ids(result) == [email]


async def test_at_k_1_without_level2_the_only_slot_is_the_best_published_row(
    engines: Any, settings: Settings
) -> None:
    w, deps = await world(engines, settings)
    rows = [
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i})) for i in range(3)
    ]
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=1
    )
    assert ids(result) == rows[:1]


async def test_at_k_2_one_slot_each(engines: Any, settings: Settings) -> None:
    w, deps = await world(engines, settings)
    for i in range(4):
        await w.add("g", f"global guide row {i}", vec({0: 1.0, i + 1: 0.2 * i}))
    email = await w.add("a", "zzz private note", axis(40))
    result = await search_scopes(
        deps, TenantContext(w.t["a"]), w.probe("guide row", vec({0: 1.0})), k=2
    )
    assert email in ids(result)
    assert [h.scope for h in result.hits].count("global") == 1


async def test_search_scopes_refuses_k_below_one(engines: Any, settings: Settings) -> None:
    w, deps = await world(engines, settings)
    with pytest.raises(ValueError, match="k"):
        await search_scopes(deps, TenantContext(w.t["a"]), w.probe("x", vec({0: 1.0})), k=0)
