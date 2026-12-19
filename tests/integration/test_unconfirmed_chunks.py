"""ADR 0059 through the real app and Postgres: text of unknown state comes back in its own labelled
list, only when asked for, and changes nothing else. Vectors are controlled; text is fictitious."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.models.context import TenantContext
from core.models.search import Filters
from core.retrieval.scope import RetrievalDeps, search_scopes
from tests.fakes import FakeLitellm, make_app, token_for
from tests.integration.test_route import put
from tests.search_helpers import GLOBAL, World, axis

pytestmark = pytest.mark.integration
BLIND = ["unknown", "varies_unspecified"]


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    app = make_app(w.settings, FakeLitellm())
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    yield {"http": http, "w": w, "engines": engines, "settings": w.settings}
    await http.aclose()
    await app.state.engine.dispose()


async def ask(env: Any, *states: str, flag: bool | None = True, **over: Any) -> dict[str, Any]:
    label = over.pop("class_label", None)
    body = {"query": "who writes this", "filters": {"jurisdictions": list(states), "class_label": label}}  # fmt: skip
    body |= {} if flag is None else {"include_unconfirmed": flag}
    tok = {"Authorization": "Bearer " + token_for(env["settings"], env["w"].t["a"])}
    r = await env["http"].post("/v1/retrieve", json={**body, **over}, headers=tok)
    assert r.status_code == 200, r.text
    return r.json()


def ids(chunks: list[dict[str, Any]]) -> list[str]:
    return [c["chunk_id"] for c in chunks]


@pytest.mark.parametrize("mode", BLIND)
async def test_an_unconfirmed_chunk_is_never_in_chunks(env: Any, mode: str) -> None:
    known = await env["w"].add("g", "names texas", axis(0))
    blind = await env["w"].add("g", "names no state", axis(0), mode=mode, jurisdictions=())
    j = await ask(env, "US-TX")
    assert ids(j["chunks"]) == [str(known)]
    assert ids(j["unconfirmed_chunks"]) == [str(blind)]


async def test_each_unconfirmed_chunk_says_so_and_is_cited(env: Any) -> None:
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    (c,) = (await ask(env, "US-TX"))["unconfirmed_chunks"]
    assert c["jurisdiction_status"] == "not_established"
    assert c["jurisdiction_reason"] == "guide_names_no_states"
    assert c["not_established_for"] == ["US-TX"]
    assert c["citation"]["page"] == 3 and c["citation"]["document_id"]  # invariant 11
    assert c["placement"]["status"] == "not_evaluated"  # invariant 13


async def test_a_chunk_naming_only_other_states_is_in_neither_list(env: Any) -> None:
    await env["w"].add("g", "names ohio", axis(0), jurisdictions=("US-OH",))
    j = await ask(env, "US-TX")
    assert (j["chunks"], j["unconfirmed_chunks"]) == ([], [])


@pytest.mark.parametrize(
    "body",
    [
        "Widgets. Not available in: CA, TX, WA",  # refuses the asked state
        "AZ, NV, TX: no new widgets",  # a rule for the asked state
        "Widgets: yes. Row note: not eligible: FL, NY",  # other states, in a note
        "Widgets are limited in Florida",
    ],
)
async def test_text_that_names_any_state_is_never_labelled_as_naming_none(
    env: Any, body: str
) -> None:
    """Enrichment stores these with an unknown state too (audit, 2026-12-17): the label would be false."""
    await env["w"].add("g", body, axis(0), mode="unknown", jurisdictions=())
    assert (await ask(env, "US-TX"))["unconfirmed_chunks"] == []


async def test_a_guide_titled_for_a_state_is_not_a_guide_that_names_none(env: Any) -> None:
    other = await env["w"].add("g", "widgets", axis(5), jurisdictions=("US-AZ",))
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    assert (await ask(env, "US-TX"))[
        "unconfirmed_chunks"
    ]  # a state named in one row is not a title
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(text("UPDATE chunk_ledger SET mode_inherited = true WHERE chunk_id = :c"), {"c": other})  # fmt: skip
    assert (await ask(env, "US-TX"))["unconfirmed_chunks"] == []


async def test_text_left_out_does_not_use_up_the_list(env: Any) -> None:
    for n in range(3):
        await env["w"].add("g", f"Widget {n}: not in TX, CA", axis(0), mode="unknown", jurisdictions=())  # fmt: skip
    good = await env["w"].add("g", "names no state", axis(1), mode="unknown", jurisdictions=())
    assert ids((await ask(env, "US-TX", k=1))["unconfirmed_chunks"]) == [str(good)]


async def test_the_list_is_never_longer_than_k_and_its_time_is_reported(env: Any) -> None:
    for n in range(3):
        await env["w"].add("g", f"no state {n}", axis(0), mode="unknown", jurisdictions=())
    j = await ask(env, "US-TX", k=2)
    assert len(j["unconfirmed_chunks"]) == 2 and j["timings_ms"]["unconfirmed"] > 0


@pytest.mark.parametrize("place", ["US-GU", "CA-ON"])
async def test_a_territory_or_a_province_gets_nothing_from_a_us_guide(env: Any, place: str) -> None:
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    assert (await ask(env, place))["unconfirmed_chunks"] == []


async def test_a_mixed_question_says_which_states_the_text_is_unconfirmed_for(env: Any) -> None:
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    (c,) = (await ask(env, "US-GU", "CA-ON", "US-TX"))["unconfirmed_chunks"]
    assert c["not_established_for"] == ["US-TX"]


async def test_a_canadian_guide_is_unconfirmed_for_a_province_and_not_for_a_state(env: Any) -> None:
    await env["w"].add("g", "names no province", axis(0), mode="unknown", jurisdictions=())
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(text("UPDATE carriers SET country = 'CA' WHERE carrier_id = :c"), {"c": env["w"].carrier})  # fmt: skip
    (c,) = (await ask(env, "CA-ON"))["unconfirmed_chunks"]
    assert c["not_established_for"] == ["CA-ON"]
    assert (await ask(env, "US-TX"))["unconfirmed_chunks"] == []


async def test_text_with_no_carrier_has_no_country_and_stays_out(env: Any) -> None:
    await env["w"].add("g", "no carrier", axis(0), mode="unknown", jurisdictions=(), carrier=False)
    assert (await ask(env, "US-TX"))["unconfirmed_chunks"] == []


@pytest.mark.parametrize("flag", [None, False])
async def test_without_the_flag_the_list_is_empty(env: Any, flag: bool | None) -> None:
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    assert (await ask(env, "US-TX", flag=flag))["unconfirmed_chunks"] == []


async def test_no_state_and_no_licence_gives_no_unconfirmed_text(env: Any) -> None:
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    assert (await ask(env))["unconfirmed_chunks"] == []


async def test_without_global_no_unconfirmed_text_is_returned(env: Any) -> None:
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    assert (await ask(env, "US-TX", include_global=False))["unconfirmed_chunks"] == []


async def test_the_flag_changes_no_chunk_no_verdict_and_no_gap(env: Any) -> None:
    label = f"Fictitious class {uuid4().hex[:8]}"
    await env["w"].add("g", "names texas", axis(0))
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    await put(env["engines"], GLOBAL, env["w"].carrier, label=label)
    for state in ("US-TX", "US-OH"):  # a verdict, and a gap
        on = await ask(env, state, class_label=label)
        off = await ask(env, state, flag=False, class_label=label)
        assert on["unconfirmed_chunks"] and not off["unconfirmed_chunks"]
        assert (on["chunks"], on["resolution"]) == (off["chunks"], off["resolution"])


async def test_unconfirmed_text_never_takes_a_slot_from_confirmed_text(env: Any) -> None:
    known = await env["w"].add("g", "names texas", axis(1))  # a worse match
    await env["w"].add("g", "names no state", axis(0), mode="unknown", jurisdictions=())
    assert ids((await ask(env, "US-TX", k=1))["chunks"]) == [str(known)]


async def blind_search(env: Any, *countries: str) -> list[Any]:
    """The search alone: later checks would hide a filter that stopped working."""
    w = env["w"]
    deps = RetrievalDeps(env["engines"][DbRole.API], object(), w.settings)  # type: ignore[arg-type]
    probe = w.probe("widgets", axis(0), Filters(blind_countries=countries))
    return [
        h.chunk_id for h in (await search_scopes(deps, TenantContext(w.t["a"]), probe, k=9)).hits
    ]


async def test_the_unknown_state_search_itself_finds_no_confirmed_chunk(env: Any) -> None:
    await env["w"].add("g", "widgets", axis(0), jurisdictions=("US-OH",))
    blind = await env["w"].add("g", "widgets too", axis(0), mode="unknown", jurisdictions=())
    assert await blind_search(env, "US") == [blind]


async def test_the_unknown_state_search_itself_keeps_to_the_carriers_country(env: Any) -> None:
    await env["w"].add("g", "widgets", axis(0), mode="unknown", jurisdictions=())
    assert await blind_search(env, "CA") == []
