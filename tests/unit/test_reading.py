"""Reading a document's structure through the cache and the `structure` task (ADR 0056). A fake
gateway and an in-memory cache; synthetic words, no carrier content."""

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

import core.reading as reading
from core.llm.errors import GatewayError, OffSchemaError
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.context import CallScope
from core.models.reading import ReadingKey
from core.parsing.structure_schema import OutlineReading, PageStructure
from core.reading import ReadDeps, read_structure, structure_version
from tests.conftest import build_settings

pytestmark = pytest.mark.unit
SCOPE = CallScope("GLOBAL", "trace-1")


def page(n: int, words: int) -> Page:
    ws = tuple(Word(f"word {i}", BBox(50, 20 + 12 * i, 120, 30 + 12 * i)) for i in range(words))
    return Page(n, 600.0, 800.0, ws, ())


DOC = ParsedDocument((page(1, 25), page(2, 3), page(3, 25)), "liteparse", "x")


class Cache:
    def __init__(self) -> None:
        self.rows: dict[ReadingKey, dict[str, Any]] = {}

    async def fetch(self, key: ReadingKey) -> dict[str, Any] | None:
        return self.rows.get(key)

    async def insert(self, key: ReadingKey, reading: dict[str, Any]) -> None:
        self.rows.setdefault(key, reading)


class Gateway:
    def __init__(self, fail: Sequence[Exception] = (), wait: float = 0.0) -> None:
        self.calls: list[str] = []
        self.fail = list(fail)
        self.wait = wait

    async def llm_read_page(
        self,
        system: str,
        data_text: str,
        schema: Any,
        scope: CallScope,
        images: Sequence[bytes] = (),
    ) -> Any:
        self.calls.append("outline" if schema is OutlineReading else "page")
        if self.wait:
            await asyncio.sleep(self.wait)
        if self.fail:
            raise self.fail.pop(0)
        return schema()


@pytest.fixture(autouse=True)
def no_render(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        reading, "render_pages", lambda data, pages, dpi: {p: b"png" for p in pages}
    )


def deps(gw: Gateway | None, cache: Cache, **settings: object) -> ReadDeps:
    return ReadDeps(gw, cache, build_settings(**settings))


async def test_pages_with_enough_runs_are_read_twice_and_cached() -> None:
    gw, cache = Gateway(), Cache()
    got = await read_structure(deps(gw, cache), DOC, b"%PDF", SCOPE)
    assert gw.calls.count("outline") == 1 and gw.calls.count("page") == 4  # page 2 has 3 runs
    assert sorted(got.pages) == [1, 3] and all(len(r) == 2 for r in got.pages.values())
    assert len(cache.rows) == 5


async def test_a_second_read_of_the_same_bytes_calls_no_model() -> None:
    cache = Cache()
    await read_structure(deps(Gateway(), cache), DOC, b"%PDF", SCOPE)
    again = Gateway()
    got = await read_structure(deps(again, cache), DOC, b"%PDF", SCOPE)
    assert again.calls == [] and sorted(got.pages) == [1, 3]


async def test_a_rederivation_reads_the_cache_only() -> None:
    cache = Cache()
    first = await read_structure(deps(Gateway(), cache), DOC, b"%PDF", SCOPE)
    cached = await read_structure(deps(None, cache), DOC, b"%PDF", SCOPE)
    assert cached.pages == first.pages and cached.version == first.version
    assert (await read_structure(deps(None, Cache()), DOC, b"%PDF", SCOPE)).pages == {}


async def test_a_failed_read_leaves_the_page_without_it_and_off_schema_is_tried_once_more() -> None:
    gw = Gateway(fail=[OffSchemaError("x")])  # the outline call fails once off schema, then works
    got = await read_structure(deps(gw, Cache(), structure_reads=1), DOC, b"%PDF", SCOPE)
    assert gw.calls.count("outline") == 2 and sorted(got.pages) == [1, 3]
    broken = Gateway(fail=[GatewayError("down")] * 10)
    got = await read_structure(deps(broken, Cache(), structure_reads=1), DOC, b"%PDF", SCOPE)
    assert got.pages == {}


async def test_reading_stops_at_its_budget() -> None:
    got = await read_structure(
        deps(Gateway(wait=5.0), Cache(), structure_budget_seconds=0), DOC, b"%PDF", SCOPE
    )
    assert got.pages == {}


def test_the_reader_version_changes_with_the_model_behind_the_alias() -> None:
    assert structure_version(build_settings()) != structure_version(
        build_settings(structure_reader_model="another-model")
    )
    assert isinstance(PageStructure(), PageStructure)
