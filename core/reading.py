"""Read a carrier PDF's structure (ADR 0056). A module, not a package, like core/ingest.py.

IO in one place: the reading cache (`page_readings`) and the gateway's `structure` task. Everything a
reading becomes is decided in pure code elsewhere (core/parsing, core/chunking/structure_chunks.py).

- The document's outline is read once, text only; each page with enough runs is read `structure_reads`
  times, image and numbered runs. A reading is cached under what the model was shown (the page's runs
  and marks, and the outline context) and the reader version, so unchanged pages are never read twice
  and a re-derivation (`cached_only`) never calls a model.
- A failed, refused or off-schema read (after one more try) is a page without that read: the page keeps
  today's chunks. Reading stops at `structure_budget_seconds`; what is not read by then is not read.
- Carrier documents only: the caller never passes a tenant's (invariant 16, ruling R5).
"""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from core.chunking.parse import render_pages
from core.config.settings import Settings
from core.config.tasks import Task
from core.db import AsyncEngine, plain_session
from core.db.repositories.readings import fetch_page_reading, insert_page_reading
from core.enrichment.reader_version import reader_version
from core.llm.errors import GatewayError, OffSchemaError
from core.models.blocks import ParsedDocument
from core.models.context import GLOBAL, CallScope
from core.models.reading import ReadingKey
from core.parsing.outline import (
    Outline,
    build_outline,
    heading_texts,
    page_context,
    render_outline_input,
)
from core.parsing.page_index import PageIndex, index_page, render_index
from core.parsing.readings import Readings
from core.parsing.structure_schema import (
    OUTLINE_SYSTEM,
    OUTLINE_VERSION,
    PAGE_SYSTEM,
    PROMPT_VERSION,
    OutlineReading,
    PageStructure,
)

T = TypeVar("T", bound=BaseModel)
ASK = "Map the structure of the attached page. Outline context, then the page's runs:"


class PageReader(Protocol):
    async def llm_read_page(
        self,
        system: str,
        data_text: str,
        schema: type[T],
        scope: CallScope,
        images: Sequence[bytes] = (),
    ) -> T: ...


class ReadingCache(Protocol):
    async def fetch(self, key: ReadingKey) -> dict[str, Any] | None: ...
    async def insert(self, key: ReadingKey, reading: dict[str, Any]) -> None: ...


class DbReadingCache:
    """The `page_readings` table, one short transaction per read or write (no session held while a
    model is asked)."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def fetch(self, key: ReadingKey) -> dict[str, Any] | None:
        async with plain_session(self._engine) as s:
            return await fetch_page_reading(s, key)

    async def insert(self, key: ReadingKey, reading: dict[str, Any]) -> None:
        async with plain_session(self._engine) as s:
            await insert_page_reading(s, key, reading)


@dataclass(frozen=True)
class ReadDeps:
    gateway: PageReader | None  # None: cached readings only (re-derivation)
    cache: ReadingCache
    settings: Settings


def structure_version(settings: Settings) -> str:
    """The reader version: prompts and the model behind the `structure` alias (ADR 0056 decision 6)."""
    alias = settings.task_models[Task.STRUCTURE].alias
    return reader_version(
        f"{PROMPT_VERSION}/{OUTLINE_VERSION}", f"{alias}:{settings.structure_reader_model}"
    )


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def page_key(index: PageIndex, context: str) -> str:
    """What the model is shown of a page, as a key: its runs, its marks and its outline context."""
    marks = "\n".join(f"{m.signature} {m.box.x0:.0f},{m.box.y0:.0f}" for m in index.marks)
    return _key(f"{render_index(index)}\x1f{marks}\x1f{context}")


async def _cached_or_read[T: BaseModel](
    deps: ReadDeps, key: ReadingKey, schema: type[T], call: Callable[[], Awaitable[T]] | None
) -> T | None:
    found = await deps.cache.fetch(key)
    if found is not None:
        return schema.model_validate(found)
    if call is None:
        return None
    try:
        try:
            got = await call()
        except OffSchemaError:  # one more try; a reply off the shape is never repaired
            got = await call()
    except (GatewayError, OffSchemaError):
        return None
    await deps.cache.insert(key, got.model_dump())
    return got


async def _outline(
    deps: ReadDeps, version: str, indexes: list[PageIndex], scope: CallScope
) -> Outline:
    text = render_outline_input(indexes)
    gw = deps.gateway

    async def call() -> OutlineReading:
        assert gw is not None
        return await gw.llm_read_page(OUTLINE_SYSTEM, text, OutlineReading, scope)

    key = ReadingKey("outline", _key(text), version, 1)
    read = await _cached_or_read(deps, key, OutlineReading, call if gw else None)
    return build_outline(indexes, read or OutlineReading())


def _dpi(settings: Settings, index: PageIndex) -> int:
    return min(
        settings.structure_dpi, int(settings.structure_max_px * 72 / max(index.width, index.height))
    )


def _images(deps: ReadDeps, data: bytes, wanted: list[PageIndex]) -> dict[int, bytes]:
    """Page images at the reader's resolution, the longest side capped (a slide-sized page was refused)."""
    out: dict[int, bytes] = {}
    for dpi in sorted({_dpi(deps.settings, p) for p in wanted}):
        out.update(
            render_pages(data, [p.page for p in wanted if _dpi(deps.settings, p) == dpi], dpi=dpi)
        )
    return out


async def read_structure(
    deps: ReadDeps, doc: ParsedDocument, data: bytes, scope: CallScope
) -> Readings:
    """The document's outline and its pages' reads, from the cache or the `structure` task."""
    s, version = deps.settings, structure_version(deps.settings)
    deadline = asyncio.get_running_loop().time() + s.structure_budget_seconds
    indexes = [index_page(p) for p in doc.pages]
    try:
        outline = await asyncio.wait_for(
            _outline(deps, version, indexes, scope), s.structure_budget_seconds
        )
    except TimeoutError:  # no outline: pages are read without one
        outline = build_outline(indexes, OutlineReading())
    texts = heading_texts(outline, indexes)
    wanted = [p for p in indexes if len(p.runs) >= s.structure_min_runs]
    contexts = {p.page: page_context(outline, p, texts) for p in wanted}
    images = await asyncio.to_thread(_images, deps, data, wanted) if deps.gateway else {}
    gate = asyncio.Semaphore(s.structure_concurrency)

    async def one(p: PageIndex, n: int) -> tuple[int, int, PageStructure | None]:
        key = ReadingKey("page", page_key(p, contexts[p.page]), version, n)
        ask = f"{ASK}\n{contexts[p.page]}\n\n{render_index(p)}"
        gw = deps.gateway

        async def call() -> PageStructure:
            assert gw is not None
            return await gw.llm_read_page(PAGE_SYSTEM, ask, PageStructure, scope, (images[p.page],))

        async with gate:
            return p.page, n, await _cached_or_read(deps, key, PageStructure, call if gw else None)

    jobs = [
        asyncio.ensure_future(one(p, n)) for p in wanted for n in range(1, s.structure_reads + 1)
    ]
    left = max(0.0, deadline - asyncio.get_running_loop().time())
    done, pending = await asyncio.wait(jobs, timeout=left) if jobs else (set(), set())
    for job in pending:
        job.cancel()
    got = sorted(
        j.result() for j in done if not j.cancelled() and j.exception() is None and j.result()[2]
    )
    pages: dict[int, list[PageStructure]] = {}
    for page, _n, read in got:  # in read order, so the choice among reads never depends on timing
        if read is not None:
            pages.setdefault(page, []).append(read)
    return Readings(
        version, {p.page: p for p in indexes}, outline, {k: tuple(v) for k, v in pages.items()}
    )


StructureReader = Callable[[ParsedDocument, bytes], Awaitable[Readings]]


def structure_reader(
    settings: Settings, engine: AsyncEngine, gateway: PageReader | None, scope: CallScope
) -> StructureReader | None:
    """One run's reader: None unless reading is on and the run is a carrier's (invariant 16, R5).
    No gateway: cached readings only, so a re-derivation yields what the ingest did and asks nothing."""
    if not settings.structure_reading_enabled or scope.tenant_id != GLOBAL:
        return None
    deps = ReadDeps(gateway, DbReadingCache(engine), settings)

    async def read(doc: ParsedDocument, data: bytes) -> Readings:
        return await read_structure(deps, doc, data, scope)

    return read
