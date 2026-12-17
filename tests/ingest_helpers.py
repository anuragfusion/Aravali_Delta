"""Shared pieces for the ingest-job tests: an in-memory object store, a fake gateway, and a
synthetic document whose sections can be edited one at a time. All text is obviously synthetic."""

import re
from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any
from uuid import uuid4

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.runs import insert_run
from core.ingest import IngestDeps
from core.models.appetite import AppetiteDraft
from core.models.blocks import Page, ParsedDocument
from core.models.ingest import IncomingChunk
from core.models.runs import Queue
from tests.unit.pdf_builders import word


class MemStore:
    """ObjectStore in memory; remembers what was asked of it."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.calls: list[str] = []
        self.reported_size: int | None = None

    async def put(self, tenant_id: str, key: str, data: bytes) -> None:
        self.objects[(tenant_id, key)] = data

    async def get(self, tenant_id: str, key: str) -> bytes:
        self.calls.append("get")
        return self.objects[(tenant_id, key)]

    async def size(self, tenant_id: str, key: str) -> int:
        self.calls.append("size")
        if self.reported_size is not None:
            return self.reported_size
        return len(self.objects[(tenant_id, key)])

    async def delete_tenant(self, tenant_id: str) -> int:
        return 0


class CountingClassifier:
    """A fake gateway: counts embedding calls, and can fail them."""

    def __init__(self) -> None:
        self.embed_calls: list[int] = []
        self.embed_fails = False

    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]:
        from core.llm.errors import GatewayError

        if self.embed_fails:
            raise GatewayError("embedding provider is down")
        self.embed_calls.append(len(texts))
        return [[0.1, 0.2, 0.3] for _ in texts]


def prose_document(n: int = 42, edited: Iterable[int] = (), pad: int = 0) -> ParsedDocument:
    """`n` headed sections, one prose chunk each (ADR 0056: tables are the reader's, so the chunker
    sees text only). `edited` sections carry different text, so exactly those chunks differ between
    two versions. `pad` lengthens each section's text (a chunk longer than a preview cap)."""
    changed, words, y = set(edited), [], 60.0
    for i in range(n):
        body = f"Synthetic text {i}" + (" edited" if i in changed else "") + " x" * (pad // 2)
        words += [word(f"Section {i}", 60.0, y, 120.0, 16.0), word(body, 60.0, y + 24, 300.0),
                  word("Second synthetic line", 60.0, y + 36, 300.0)]  # fmt: skip
        y += 60
    return ParsedDocument((Page(1, 700.0, y + 40, tuple(words), (), ()),), "synthetic", "0")


ITEM = re.compile(r"\bSynthetic text (\d+)\b")


def item_of(chunk: IncomingChunk) -> int | None:
    """The section number of a `prose_document` chunk, or None for any other chunk."""
    m = ITEM.search(chunk.text) if chunk.chunk_kind == "prose" else None
    return int(m.group(1)) if m else None


def reader_drafts(
    monkeypatch: Any, draft_for: Callable[[IncomingChunk], AppetiteDraft | None]
) -> None:
    """Stands in for the page reader in ingest AND re-enrich: each chunk gets `draft_for(chunk)` as its
    one row, or none. Rows then flow as the reader's do. (Replaces patching the pattern writer, ADR 0056.)"""
    import core.re_enrich as re_enrich_mod
    import core.reader_run as reader_run
    from core.enrichment.reader_ingest import ReaderResult

    async def fake(deps: Any, inputs: Any, data: Any, doc: Any, chunks: Any) -> ReaderResult:
        out = [replace(c, appetite=(d,) if (d := draft_for(c)) else ()) for c in chunks]
        return ReaderResult(out, {})

    monkeypatch.setattr(reader_run, "run_reader", fake)
    monkeypatch.setattr(re_enrich_mod, "run_reader", fake)


def deps(
    engines: Any, settings: Settings, queue: Queue, store: MemStore, gateway: CountingClassifier
) -> IngestDeps:
    role = DbRole.GLOBAL if queue is Queue.GLOBAL else DbRole.TENANT
    return IngestDeps(queue, engines[role], gateway, store, settings)


SALT = b"\n%test-source:"  # a PDF comment after %%EOF: parsers ignore it


def salted(data: bytes, source: Any) -> bytes:
    """One source's copy of fixture bytes. The test DB is shared across tests, and the same bytes live
    under two sources of one tenant are refused (migration 0029), so each source gets its own copy."""
    return data + SALT + str(source).encode()


def unsalted(data: bytes) -> bytes:
    """The fixture bytes a salted copy was made from: what a read_pdf lookup is keyed on."""
    return data.split(SALT, 1)[0]


async def start_run(  # noqa: PLR0913 - a test helper: every field of a run, by name
    engines: Any,
    store: MemStore,
    *,
    tenant: str,
    queue: Queue,
    source: Any,
    data: bytes = b"v1",
    salt: bool = True,
) -> Any:
    """A pending run whose bytes are in the store under the key the run row names. The bytes carry
    the source id (see `salted`): two sources never hold the same bytes, as two real guides do not."""
    run_id, key = uuid4(), f"uploads/{uuid4()}.pdf"
    await store.put(tenant, key, salted(data, source) if salt else data)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await insert_run(
            s, run_id=run_id, tenant_id=tenant, queue=queue, trace_id=uuid4(),
            source_object_key=key, source_id=source,
        )  # fmt: skip
    return run_id
