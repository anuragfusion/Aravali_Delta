"""retrieve_resolved: chunks AND resolution from one tenant context, against real Postgres. The caller
resolves entities and names them; this layer never reads them out of the question. Vectors are
controlled; everything is fictitious."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.models.context import TenantContext
from core.models.resolve import Truncated
from core.retrieval.scope import RetrievalDeps
from core.retrieve_all import RetrieveRequest, retrieve_resolved
from tests.factories import GLOBAL, make_carrier
from tests.integration.test_assemble import licence
from tests.integration.test_route import put
from tests.search_helpers import DIM, World, axis

pytestmark = pytest.mark.integration


class Embedder:
    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]:
        return [[1.0] + [0.0] * (DIM - 1) for _ in texts]


async def setup(engines: Any, settings: Settings, **cfg: Any) -> tuple[World, RetrievalDeps, str]:
    w = await World(engines, settings).build()
    s = w.settings.model_copy(update=cfg)
    return (
        w,
        RetrievalDeps(engines[DbRole.API], Embedder(), s),
        f"Fictitious class {uuid4().hex[:8]}",
    )


def ask(label: str | None, **kw: Any) -> RetrieveRequest:
    return RetrieveRequest(query="who writes this", class_label=label, **kw)


async def go(deps: RetrievalDeps, tenant: str, r: RetrieveRequest) -> Any:
    return await retrieve_resolved(deps, TenantContext(tenant), r, "trace-1")


async def extra_carrier(engines: Any) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_carrier(s)


async def test_chunks_and_resolution_come_back_together(engines: Any, settings: Settings) -> None:
    w, deps, label = await setup(engines, settings)
    chunk = await w.add("g", "global guide row", axis(0))
    await put(engines, GLOBAL, w.carrier, label=label)
    out = await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,)))
    assert [h.chunk_id for h in out.result.hits] == [chunk]
    ms = out.resolved.resolution.by_lob["TEST_LOB"]
    assert ms.matrix == {str(w.carrier): {"US-TX": "writes"}}
    assert out.resolved.jurisdiction_basis == "request"


async def test_no_state_means_the_licensed_set_and_says_so(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    await put(engines, GLOBAL, w.carrier, label=label)
    await licence(engines, w.t["a"], "US-TX")
    out = await go(deps, w.t["a"], ask(label, carrier_ids=(w.carrier,)))
    assert out.resolved.jurisdiction_basis == "tenant_licensed_set"
    assert out.resolved.resolution.by_lob["TEST_LOB"].states == ("US-TX",)


async def test_no_state_and_no_licence_is_an_empty_answer_never_all_states(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    await put(engines, GLOBAL, w.carrier, label=label)
    out = await go(deps, w.t["a"], ask(label, carrier_ids=(w.carrier,)))
    assert (
        out.resolved.resolution.by_lob.get("TEST_LOB") is None
        or not out.resolved.resolution.by_lob["TEST_LOB"].states
    )


async def test_no_class_label_skips_resolution_and_still_returns_chunks(
    engines: Any, settings: Settings
) -> None:
    w, deps, _ = await setup(engines, settings)
    chunk = await w.add("g", "global guide row", axis(0))
    out = await go(deps, w.t["a"], ask(None, jurisdictions=("US-TX",), carrier_ids=(w.carrier,)))
    assert (out.resolved.resolution.skipped, out.resolved.resolution.by_lob) == (
        "no_class_label",
        {},
    )
    assert [h.chunk_id for h in out.result.hits] == [chunk]


async def test_a_chunkless_answer_with_a_gap_is_a_successful_response(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    out = await go(
        deps,
        w.t["a"],
        ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,), lob_codes=("TEST_LOB",)),
    )
    assert out.result.hits == ()
    assert [g.code for g in out.resolved.resolution.by_lob["TEST_LOB"].gaps] == [
        "no_appetite_established"
    ]


async def test_no_carrier_derives_them_from_the_rows_and_reports_nothing_cut(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    other = await extra_carrier(engines)
    await put(engines, GLOBAL, w.carrier, label=label)
    await put(engines, GLOBAL, other, label=label)
    out = await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",)))
    assert set(out.resolved.resolution.by_lob["TEST_LOB"].matrix) == {str(w.carrier), str(other)}
    assert out.resolved.resolution.truncated is None


async def test_a_cut_is_reported_never_silent(engines: Any, settings: Settings) -> None:
    w, deps, label = await setup(engines, settings, max_resolved_carriers=1)
    other = await extra_carrier(engines)
    await put(engines, GLOBAL, w.carrier, label=label)
    await put(engines, GLOBAL, other, label=label)
    out = await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",)))
    assert out.resolved.resolution.truncated == Truncated(matched=2, resolved=1)
    assert len(out.resolved.resolution.by_lob["TEST_LOB"].matrix) == 1


async def test_no_line_resolves_over_the_lines_of_the_matching_rows(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    await put(engines, GLOBAL, w.carrier, label=label)
    out = await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,)))
    assert list(out.resolved.resolution.by_lob) == ["TEST_LOB"]


async def test_as_of_is_honoured_by_the_resolution(engines: Any, settings: Settings) -> None:
    w, deps, label = await setup(engines, settings)
    await put(engines, GLOBAL, w.carrier, label=label, valid_to="2025-12-31")
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,), lob_codes=("TEST_LOB",))
    out = await go(deps, w.t["a"], r)
    assert (
        out.resolved.resolution.by_lob["TEST_LOB"].matrix[str(w.carrier)]["US-TX"]
        == "not_established"
    )


async def test_another_agencys_chunks_and_rows_never_reach_the_answer(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    theirs = await w.add("b", "agency b private note", axis(0))
    await put(engines, w.t["b"], w.carrier, label=label, appetite="declined")
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,), lob_codes=("TEST_LOB",))
    out = await go(deps, w.t["a"], r)
    assert theirs not in [h.chunk_id for h in out.result.hits]
    assert (
        out.resolved.resolution.by_lob["TEST_LOB"].matrix[str(w.carrier)]["US-TX"]
        == "not_established"
    )


async def test_without_global_no_global_chunk_is_returned(engines: Any, settings: Settings) -> None:
    w, deps, label = await setup(engines, settings)
    await w.add("g", "global guide row", axis(0))
    out = await go(deps, w.t["a"], ask(label, include_global=False, jurisdictions=("US-TX",)))
    assert out.result.hits == ()


async def test_the_cache_token_moves_when_a_scope_read_changes_and_not_otherwise(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,))
    first = (await go(deps, w.t["a"], r)).resolved.cache_token
    assert (await go(deps, w.t["a"], r)).resolved.cache_token == first
    await bump(engines, w.t["b"], w.t["b"])  # another agency's write
    assert (await go(deps, w.t["a"], r)).resolved.cache_token == first
    await bump(engines, w.t["a"], w.t["a"])
    assert (await go(deps, w.t["a"], r)).resolved.cache_token != first
    mid = (await go(deps, w.t["a"], r)).resolved.cache_token
    await bump(engines, f"GLOBAL:{w.carrier}", GLOBAL)  # a carrier it read
    assert (await go(deps, w.t["a"], r)).resolved.cache_token != mid


async def test_the_token_is_opaque_and_does_not_expose_a_counter(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    await bump(engines, f"GLOBAL:{w.carrier}", GLOBAL)
    tok = (
        await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,)))
    ).resolved.cache_token
    assert len(tok) == 64 and tok == tok.lower()  # a digest, not "GLOBAL:...=3"


async def bump(engines: Any, key: str, tenant: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES (:k, :t, 1) "
                "ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1"
            ),
            {"k": key, "t": tenant},
        )


async def test_the_token_covers_every_global_carrier_the_chunk_search_could_return(
    engines: Any, settings: Settings
) -> None:
    # no carrier named: the search spans all of GLOBAL, so any carrier's republish must move the token
    w, deps, label = await setup(engines, settings)
    other = await extra_carrier(engines)
    r = ask(label, jurisdictions=("US-TX",))
    first = (await go(deps, w.t["a"], r)).resolved.cache_token
    await bump(engines, f"GLOBAL:{other}", GLOBAL)
    assert (await go(deps, w.t["a"], r)).resolved.cache_token != first


async def test_a_named_carrier_ignores_the_republish_of_an_unrelated_one(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings)
    other = await extra_carrier(engines)
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,))
    first = (await go(deps, w.t["a"], r)).resolved.cache_token
    await bump(engines, f"GLOBAL:{other}", GLOBAL)
    assert (await go(deps, w.t["a"], r)).resolved.cache_token == first


async def test_the_token_is_keyed_with_a_server_secret_so_it_cannot_be_ground_back_to_counters(
    engines: Any, settings: Settings
) -> None:
    from pydantic import SecretStr

    w, deps, label = await setup(engines, settings)
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,))
    t1 = (await go(deps, w.t["a"], r)).resolved.cache_token
    other = RetrievalDeps(
        deps.engine,
        deps.gateway,
        deps.settings.model_copy(
            update={"cache_token_secret": SecretStr("another-secret-value-123456789012")}
        ),
    )
    assert (await go(other, w.t["a"], r)).resolved.cache_token != t1


async def test_rotating_the_jwt_secret_does_not_move_the_cache_token(
    engines: Any, settings: Settings
) -> None:
    # a security control (JWT rotation) must never be postponed because it would flush every cache
    from pydantic import SecretStr

    w, deps, label = await setup(engines, settings)
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,))
    t1 = (await go(deps, w.t["a"], r)).resolved.cache_token
    rotated = deps.settings.model_copy(
        update={"jwt_secret": SecretStr("a-rotated-jwt-secret-0123456789abcdef")}
    )
    assert (
        await go(RetrievalDeps(deps.engine, deps.gateway, rotated), w.t["a"], r)
    ).resolved.cache_token == t1


async def test_without_its_own_secret_the_token_is_refused_not_unkeyed(
    engines: Any, settings: Settings
) -> None:
    w, deps, label = await setup(engines, settings, cache_token_secret=None)
    with pytest.raises(RuntimeError, match="cache_token_secret"):
        await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,)))


async def test_a_state_request_also_returns_the_guides_naming_no_states_apart(
    engines: Any, settings: Settings
) -> None:
    """ADR 0052: the carrier's chunks whose guide names no states come back in their own list, never
    as chunks for the state and never read by resolution; a territory gets none (ADR 0033's reach)."""
    w, deps, label = await setup(engines, settings)
    texas = await w.add("g", "texas guide row", axis(0), jurisdictions=("US-TX",))
    silent = await w.add("g", "a guide row naming no states", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    out = await go(deps, w.t["a"], ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,)))
    assert [h.chunk_id for h in out.result.hits] == [texas]
    assert [h.chunk_id for h in out.result.unstated] == [silent]
    assert str(silent) not in {e.chunk_id for e in out.resolved.evidence.values()}
    far = await go(deps, w.t["a"], ask(label, jurisdictions=("US-GU",), carrier_ids=(w.carrier,)))
    assert far.result.unstated == ()


async def test_a_state_request_naming_no_carrier_still_gets_the_unstated_chunks(
    engines: Any, settings: Settings
) -> None:
    """Found running the API locally: with no carrier named, assembly returned before it read the
    reference, so `reach` was empty and the unstated list never came back (ADR 0052)."""
    w, deps, label = await setup(engines, settings)
    silent = await w.add("g", "a guide row naming no states", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    out = await go(deps, w.t["a"], ask(None, jurisdictions=("US-TX",)))
    assert silent in [h.chunk_id for h in out.result.unstated]
    assert silent not in [h.chunk_id for h in out.result.hits]


async def test_topic_order_returns_one_labelled_list_and_resolution_never_reads_it(
    engines: Any, settings: Settings
) -> None:
    """ADR 0063: the guides naming no states join the one list, labelled; resolution is unchanged and a
    territory still gets no chunk of a guide naming no states (ADR 0052 decision 3)."""
    w, deps, label = await setup(engines, settings)
    texas = await w.add("g", "texas guide row", axis(0), jurisdictions=("US-TX",))
    silent = await w.add("g", "a guide row naming no states", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    r = ask(label, jurisdictions=("US-TX",), carrier_ids=(w.carrier,), order="topic")
    out = await go(deps, w.t["a"], r)
    labels = {h.chunk_id: h.jurisdiction_match for h in out.result.hits}
    assert labels == {texas: "stated", silent: "unstated"} and out.result.unstated == ()
    assert str(silent) not in {e.chunk_id for e in out.resolved.evidence.values()}
    far = await go(deps, w.t["a"], ask(label, jurisdictions=("US-GU",), carrier_ids=(w.carrier,), order="topic"))  # fmt: skip
    assert silent not in [h.chunk_id for h in far.result.hits] and far.result.unstated == ()
