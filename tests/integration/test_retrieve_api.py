"""POST /v1/retrieve and GET /v1/carriers/{id}/appetite through the real app and Postgres (docs/03).
Vectors come from the fake gateway, so what is asserted is the contract, not ranking."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from api.schemas.evidence import EvidenceOut
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.retrieve_all import Evidence
from tests.fakes import FakeLitellm, make_app, token_for
from tests.integration.test_assemble import licence
from tests.integration.test_route import put
from tests.search_helpers import GLOBAL, World, axis

pytestmark = pytest.mark.integration
BODY = {"query": "who writes this", "filters": {"jurisdictions": ["US-TX"]}}


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    app = make_app(w.settings, FakeLitellm())
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    label = f"Fictitious class {uuid4().hex[:8]}"
    yield {"http": http, "w": w, "label": label, "settings": w.settings, "engines": engines}
    await http.aclose()
    await app.state.engine.dispose()


def auth(env: Any, who: str = "a") -> dict[str, str]:
    return {"Authorization": "Bearer " + token_for(env["settings"], env["w"].t[who])}


def body(env: Any, **filters: Any) -> dict[str, Any]:
    f = {
        "jurisdictions": ["US-TX"],
        "carrier_ids": [str(env["w"].carrier)],
        "class_label": env["label"],
    }
    return {"query": "who writes this", "filters": {**f, **filters}}


async def post(env: Any, b: dict[str, Any], who: str = "a", **h: str) -> httpx.Response:
    return await env["http"].post("/v1/retrieve", json=b, headers={**auth(env, who), **h})


async def test_no_token_is_401(env: Any) -> None:
    assert (await env["http"].post("/v1/retrieve", json=BODY)).status_code == 401


async def test_a_tenant_in_the_body_is_a_403_not_ignored(env: Any) -> None:
    r = await post(env, {**body(env), "tenant_id": "agy_x"})
    assert r.status_code == 403


async def test_class_codes_is_refused_with_400_never_answered_empty(env: Any) -> None:
    r = await post(env, body(env, class_codes=["NAICS:238160"]))
    assert r.status_code == 400


async def test_k_zero_is_422(env: Any) -> None:
    assert (await post(env, {**body(env), "k": 0})).status_code == 422


async def test_an_unknown_field_is_422_not_silently_dropped(env: Any) -> None:
    assert (await post(env, {**body(env), "wat": 1})).status_code == 422


async def test_the_whole_contract_in_one_response(env: Any) -> None:
    w = env["w"]
    await w.add("g", "global guide row", axis(0))
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    await licence(env["engines"], w.t["a"], "US-TX")
    r = await post(env, body(env), **{"X-Trace-Id": "6f1d8f3a-1b2c-4d5e-8f90-a1b2c3d4e5f6"})
    assert r.status_code == 200
    j = r.json()
    assert j["trace_id"] == "6f1d8f3a-1b2c-4d5e-8f90-a1b2c3d4e5f6"
    assert len(j["cache_token"]) == 64
    (chunk,) = j["chunks"]
    assert chunk["text"] == "global guide row" and chunk["scope"] == "global"
    assert j["unstated_chunks"] == []  # ADR 0052: every chunk here names its state
    assert chunk["jurisdiction_match"] == "stated"  # ADR 0055: how it meets the asked state (US-TX)
    assert chunk["authority"] == {"level": 3, "kind": "carrier_published", "rank": 10}
    assert {"source_id", "document_id", "page", "structural_path"} <= set(chunk["citation"])
    res = j["resolution"]
    assert res["jurisdiction_basis"] == "request"
    assert (res["truncated"], res["skipped"]) == (None, None)
    (line,) = res["lines"]
    assert line["lob_code"] == "TEST_LOB"
    (one,) = line["results"]
    assert (one["jurisdiction"], one["carrier_id"]) == ("US-TX", str(w.carrier))
    assert one["fact"]["verdict"] == "writes" and one["fact"]["winner"]
    assert one["recommendation"]["verdict"] == "no_rule"
    assert set(one["placement"]) == {
        "licence", "appointment", "loa", "appointment_type", "paper", "warnings",
    }  # fmt: skip
    assert one["placement"]["licence"] == "held"
    assert one["placement"]["appointment"] == "not_recorded"  # a missing record is never "not held"
    assert one["underwriting_fit"] == {"status": "not_evaluable", "reasons": ["no_profile"]}
    assert line["intersection"] == [str(w.carrier)]
    assert (line["gaps"], line["conflicts"], line["notices"]) == ([], [], [])
    assert set(j["timings_ms"]) >= {"assemble", "resolve"}


async def test_an_empty_chunk_list_with_a_gap_is_a_successful_response(env: Any) -> None:
    r = await post(env, body(env, lob_codes=["TEST_LOB"]))
    j = r.json()
    assert (r.status_code, j["chunks"]) == (200, [])
    (gap,) = j["resolution"]["lines"][0]["gaps"]
    assert gap == {
        "evidence": [],
        "code": "no_appetite_established", "jurisdiction": "US-TX",
        "carrier_id": str(env["w"].carrier),
    }  # fmt: skip


async def test_no_class_label_is_a_skipped_resolution_with_a_reason(env: Any) -> None:
    b = body(env)
    b["filters"].pop("class_label")
    j = (await post(env, b)).json()
    assert (j["resolution"]["skipped"], j["resolution"]["lines"]) == ("no_class_label", [])


async def test_the_appetite_endpoint_returns_the_same_resolution_object(env: Any) -> None:
    w = env["w"]
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    r = await env["http"].get(
        f"/v1/carriers/{w.carrier}/appetite",
        params={"class_label": env["label"], "jurisdiction": "US-TX", "lob": "TEST_LOB"},
        headers=auth(env),
    )
    assert r.status_code == 200
    j = r.json()
    (line,) = j["resolution"]["lines"]
    assert line["results"][0]["fact"]["verdict"] == "writes"
    assert j["rows"][0]["source_chunk_id"]  # the structured rows' citations ride along


async def test_the_appetite_endpoint_refuses_a_tenant_in_the_query(env: Any) -> None:
    r = await env["http"].get(
        f"/v1/carriers/{env['w'].carrier}/appetite",
        params={"class_label": env["label"], "tenant_id": "agy_x"},
        headers=auth(env),
    )
    assert r.status_code == 403


async def test_no_line_and_no_rows_is_a_carrier_level_gap_never_an_empty_answer(env: Any) -> None:
    res = (await post(env, body(env))).json()["resolution"]
    assert (res["skipped"], res["lines"]) == (None, [])
    assert res["gaps"] == [
        {
            "evidence": [],
            "code": "no_appetite_established",
            "jurisdiction": "US-TX",
            "carrier_id": str(env["w"].carrier),
        }
    ]


async def test_a_citation_carries_the_documents_effective_date_and_whether_it_was_inferred(
    env: Any,
) -> None:
    w = env["w"]
    chunk = await w.add("g", "global guide row", axis(0))
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "UPDATE chunk_ledger SET effective_date = '2018-04-01', effective_date_is_inferred = true WHERE chunk_id = :c"
            ),
            {"c": chunk},
        )
    c = (await post(env, body(env))).json()["chunks"][0]["citation"]
    assert (c["effective_date"], c["effective_date_is_inferred"]) == ("2018-04-01", True)


async def test_a_verdicts_citation_returns_even_when_global_is_left_out_of_the_chunk_list(
    env: Any,
) -> None:
    # include_global=false shortens the semantic chunk list only: a GLOBAL-derived verdict must still be
    # cited, or the producer sees a verdict whose source is nowhere in the response (invariant 11)
    w = env["w"]
    chunk = await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    j = (await post(env, {**body(env), "include_global": False})).json()
    assert j["chunks"] == []
    (one,) = j["resolution"]["lines"][0]["results"]
    assert one["fact"]["verdict"] == "writes"
    (cite,) = [
        c for c in j["resolution"]["citations"] if c["statement_id"] == one["fact"]["winner"]
    ]
    assert cite["chunk_id"] == str(chunk)
    assert cite["authority"]["level"] == 3 and cite["citation"]["document_id"]


async def test_a_losing_statement_is_cited_too(env: Any) -> None:
    w = env["w"]
    a = await put(env["engines"], GLOBAL, w.carrier, label=env["label"], appetite="target")
    b = await put(env["engines"], w.t["a"], w.carrier, label=env["label"], appetite="declined")
    j = (await post(env, body(env))).json()
    assert {str(a), str(b)} <= {c["chunk_id"] for c in j["resolution"]["citations"]}


async def test_every_chunk_says_whether_its_carrier_was_placed_and_if_not_why(env: Any) -> None:
    w = env["w"]
    await w.add("g", "global guide row", axis(0))
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    ok = (await post(env, body(env))).json()["chunks"][0]["placement"]
    assert ok == {"status": "resolved", "reason": None}
    b = body(env)
    b["filters"].pop("class_label")
    skipped = (await post(env, b)).json()["chunks"][0]["placement"]
    assert skipped == {"status": "not_evaluated", "reason": "outside_resolution"}


async def test_the_appetite_rows_carry_the_same_placement_note(env: Any) -> None:
    w = env["w"]
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    r = await env["http"].get(
        f"/v1/carriers/{w.carrier}/appetite",
        params={"class_label": env["label"], "jurisdiction": "US-TX", "lob": "TEST_LOB"},
        headers=auth(env),
    )
    assert r.json()["rows"][0]["placement"] == {"status": "resolved", "reason": None}


async def test_a_carrier_with_a_covering_chunk_and_no_line_is_listed_as_scope_unresolved_with_the_chunk(
    env: Any,
) -> None:
    w = env["w"]
    chunk = await w.add("g", "global guide row", axis(0))
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE vector_store SET lob_codes = ARRAY['GL'] WHERE chunk_id = :c"),
            {"c": chunk},
        )
    res = (await post(env, body(env))).json()["resolution"]
    (gap,) = res["gaps"]
    assert (gap["code"], gap["evidence"]) == ("scope_unresolved", [str(chunk)])
    assert str(chunk) in {c["chunk_id"] for c in res["citations"]}


async def test_a_guide_that_names_no_states_gives_its_verdict_marked_not_established(
    env: Any,
) -> None:
    # owner ruling 2026-12-07: "target" from a guide with no states is shown, never as a TX answer
    w = env["w"]
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"], jur=None)
    j = (await post(env, body(env))).json()
    assert j["chunks"] == []  # invariant 2: no state-filtered chunk comes from an unknown scope
    line = j["resolution"]["lines"][0]
    (one,) = line["results"]
    assert one["fact"]["verdict"] == "writes_unconfirmed"
    assert one["fact"]["jurisdiction_status"] == "not_established"
    assert one["fact"]["jurisdiction_reason"] == "guide_names_no_states"
    assert line["gaps"] == []  # the verdict is the answer; the qualifier is on it
    assert line["intersection"] == []  # not "writes in TX"
    assert line["unconfirmed"] == {str(w.carrier): ["US-TX"]}
    cited = {c["statement_id"] for c in j["resolution"]["citations"]}
    assert one["fact"]["winner"] in cited  # invariant 11: still cited


async def test_a_state_confirmed_verdict_says_confirmed_and_has_no_reason(env: Any) -> None:
    w = env["w"]
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    await licence(env["engines"], w.t["a"], "US-TX")
    line = (await post(env, body(env))).json()["resolution"]["lines"][0]
    fact = line["results"][0]["fact"]
    assert (fact["jurisdiction_status"], fact["jurisdiction_reason"]) == ("confirmed", None)
    assert line["unconfirmed"] == {} and line["intersection"] == [str(w.carrier)]


async def test_no_state_and_no_licensed_state_is_skipped_as_no_licensed_jurisdictions(
    env: Any,
) -> None:
    """Dev probe, 2026-12-08: the same request answered `lines: [], gaps: []`, a silence a producer
    cannot tell from "nothing found". The agency has no licence on record: that is what it says."""
    j = (await post(env, body(env, jurisdictions=[]))).json()
    res = j["resolution"]
    assert (res["skipped"], res["lines"], res["gaps"]) == ("no_licensed_jurisdictions", [], [])
    assert res["jurisdiction_basis"] == "tenant_licensed_set"


async def test_no_carrier_and_no_state_with_none_licensed_is_never_no_carriers(env: Any) -> None:
    """Discovery needs states; with none it never ran, so `no_carriers` would claim a search that never
    happened (dev probe row 22, 2026-12-08)."""
    b = body(env, jurisdictions=[], carrier_ids=[])
    res = (await post(env, b)).json()["resolution"]
    assert (res["skipped"], res["lines"], res["gaps"]) == ("no_licensed_jurisdictions", [], [])


async def chunk_text(env: Any, chunk: Any) -> str:
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        r = await s.execute(text("SELECT text FROM chunk_ledger WHERE chunk_id = :c"), {"c": chunk})
        return r.scalar_one()  # type: ignore[no-any-return]


def cite_of(j: dict[str, Any], chunk: Any) -> dict[str, Any]:
    (c,) = [c for c in j["resolution"]["citations"] if c["chunk_id"] == str(chunk)]
    return c


async def test_a_verdict_citation_carries_its_chunk_text(env: Any) -> None:
    chunk = await put(env["engines"], GLOBAL, env["w"].carrier, label=env["label"])
    j = (await post(env, body(env))).json()
    c = cite_of(j, chunk)
    assert c["statement_id"] and c["text"] == await chunk_text(env, chunk) and c["text"]


async def test_an_unconfirmed_verdict_is_cited_with_its_text_but_its_chunk_never_enters_the_chunk_list(
    env: Any,
) -> None:
    w = env["w"]
    chunk = await put(env["engines"], GLOBAL, w.carrier, label=env["label"], jur=None)
    j = (await post(env, body(env))).json()
    (one,) = j["resolution"]["lines"][0]["results"]
    assert one["fact"]["verdict"].endswith("_unconfirmed")
    winner = [c for c in j["resolution"]["citations"] if c["statement_id"] == one["fact"]["winner"]]
    assert winner[0]["text"] == await chunk_text(env, chunk)
    assert str(chunk) not in {c["chunk_id"] for c in j["chunks"]}  # invariant 2


def test_a_retired_citation_carries_no_text() -> None:
    assert EvidenceOut.of("stmt-1", Evidence(uuid4(), None)).text is None


async def test_gap_evidence_carries_ids_only_never_text(env: Any) -> None:
    w = env["w"]
    chunk = await w.add("g", "global guide row", axis(0))
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE vector_store SET lob_codes = ARRAY['GL'] WHERE chunk_id = :c"),
            {"c": chunk},
        )
    j = (await post(env, body(env))).json()
    (gap,) = j["resolution"]["gaps"]
    assert gap["evidence"] == [str(chunk)]
    c = cite_of(j, chunk)
    assert c["statement_id"] is None and c["text"] is None


async def test_citation_text_is_present_whatever_include_global_says(env: Any) -> None:
    chunk = await put(env["engines"], GLOBAL, env["w"].carrier, label=env["label"])
    for flag in (True, False):
        j = (await post(env, {**body(env), "include_global": flag})).json()
        assert cite_of(j, chunk)["text"] == await chunk_text(env, chunk)


async def test_a_guide_naming_no_states_comes_back_under_unstated_chunks_only(env: Any) -> None:
    """ADR 0052: same shape as a chunk, in its own list; `chunks` keeps meaning "the state asked"."""
    w = env["w"]
    await w.add("g", "a guide row naming no states", axis(0), mode="unknown", jurisdictions=())
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    await licence(env["engines"], w.t["a"], "US-TX")
    j = (await post(env, body(env))).json()
    assert j["chunks"] == []
    (apart,) = j["unstated_chunks"]
    assert apart["text"] == "a guide row naming no states" and {"citation", "authority"} <= set(
        apart
    )


async def test_topic_order_puts_the_guides_naming_no_states_in_chunks_labelled(env: Any) -> None:
    """ADR 0063: opt-in; each chunk says how it meets the state, and `unstated_chunks` is empty."""
    w = env["w"]
    await w.add("g", "a guide row naming no states", axis(0), mode="unknown", jurisdictions=())
    await put(env["engines"], GLOBAL, w.carrier, label=env["label"])
    await licence(env["engines"], w.t["a"], "US-TX")
    j = (await post(env, {**body(env), "order": "topic"})).json()
    (one,) = j["chunks"]
    assert one["text"] == "a guide row naming no states" and one["jurisdiction_match"] == "unstated"
    assert j["unstated_chunks"] == []


async def test_an_unknown_order_is_422(env: Any) -> None:
    assert (await post(env, {**body(env), "order": "relevance"})).status_code == 422
