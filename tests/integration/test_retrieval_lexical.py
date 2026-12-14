"""ADR 0058 against real Postgres: word statistics per scope and carrier, the question's words, and a
lexical arm that matches ANY of the chosen words, best matches first. Text is obviously synthetic."""

from typing import Any

import pytest

from core.config.settings import DbRole, Settings
from core.db import tenant_session
from core.db.repositories import search
from core.models.context import TenantContext
from core.models.search import Filters
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration


async def world(engines: Any, settings: Settings) -> tuple[World, dict[str, Any]]:
    w = await World(engines, settings).build()
    made = {
        "both": await w.add("g", "zebra crossing beside the quarry", axis(0)),
        "zebra": await w.add("g", "zebra stripes only", axis(1)),
    }
    for i in range(8):
        made[f"plain{i}"] = await w.add("g", f"plain filler row {i}", axis(2))
    made["other"] = await w.add("g", "zebra quarry elsewhere", axis(3), carrier=False)
    return w, made


async def test_word_statistics_count_chunks_per_scope_and_per_carrier(
    engines: Any, settings: Settings
) -> None:
    w, _ = await world(engines, settings)
    async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
        everyone, n_all = await search.fetch_word_stats(s, "GLOBAL", w.version, None)
        mine, n_mine = await search.fetch_word_stats(s, "GLOBAL", w.version, w.carrier)
    assert (n_all, n_mine) == (11, 10)
    assert everyone["zebra"] == 3 and mine["zebra"] == 2
    assert mine["filler"] == 8 and "elsewher" not in mine


async def test_the_question_words_are_its_stemmed_lexemes(engines: Any, settings: Settings) -> None:
    w, _ = await world(engines, settings)
    async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
        words = await search.fetch_query_words(s, "Do the zebras cross quarries?")
    assert sorted(words) == ["cross", "quarri", "zebra"]


async def test_any_chosen_word_matches_and_more_matches_rank_first(
    engines: Any, settings: Settings
) -> None:
    w, made = await world(engines, settings)
    q = w.probe("zebra quarry", axis(0), Filters(carrier_ids=(w.carrier,)))
    async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
        found = await search.fetch_lexical(s, q, "GLOBAL", 10, ["zebra", "quarri"])
        nothing = await search.fetch_lexical(s, q, "GLOBAL", 10, [])
    assert found[0] == made["both"] and set(found) == {made["both"], made["zebra"]}
    assert nothing == []


async def test_a_number_is_a_word_and_anything_else_is_never_written_into_the_query(
    engines: Any, settings: Settings
) -> None:
    w = await World(engines, settings).build()
    code = await w.add("g", "class code 5812 restaurants", axis(0))
    q = w.probe("5812", axis(0), Filters(carrier_ids=(w.carrier,)))
    async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
        assert await search.fetch_lexical(s, q, "GLOBAL", 10, ["5812"]) == [code]
        assert await search.fetch_lexical(s, q, "GLOBAL", 10, ["x' | '5812", "a&b"]) == []
