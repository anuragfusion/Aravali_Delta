"""Shared pieces for the ingest-job tests: an in-memory object store, a counting classifier, and a
synthetic document whose rows can be edited one at a time. All text is obviously synthetic."""

from typing import Any
from uuid import uuid4

from core.chunking.document import analyse
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.runs import insert_run
from core.enrichment.tier3_classifier import ChunkTag, TagBatch
from core.ingest import IngestDeps
from core.models.runs import Queue
from tests.unit.pdf_builders import BLUE, GREEN, RED, Spec, doc, page  # noqa: F401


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
    """Answers every row 'appetite / target' with evidence taken from the row itself."""

    def __init__(self) -> None:
        self.calls: list[int] = []
        self.embed_calls: list[int] = []
        self.embed_fails = False

    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]:
        from core.llm.errors import GatewayError

        if self.embed_fails:
            raise GatewayError("embedding provider is down")
        self.embed_calls.append(len(texts))
        return [[0.1, 0.2, 0.3] for _ in texts]

    async def llm_classify(self, system: str, data: str, schema: Any, scope: Any) -> TagBatch:
        import json

        rows = json.loads(data)
        self.calls.append(len(rows))
        return TagBatch(
            tags=[
                ChunkTag(
                    id=r["id"], document_kind="appetite", polarity="target",
                    conditional="no", evidence=" ".join(r["text"].split()[:2]),
                )
                for r in rows
            ]
        )  # fmt: skip


def table_document(n_rows: int = 42, edit: int | None = None) -> tuple[Any, Any]:
    """A parsed document and its analysis: one table of `n_rows` rows. `edit` changes ONE row's
    cell colour, so exactly one row chunk's text differs between two versions."""
    marks = {(r, 0): GREEN for r in range(n_rows)} | {(r, 1): GREEN for r in range(n_rows)}
    if edit is not None:
        marks[(edit, 0)] = RED
    d = doc(page(1, Spec([f"Row {i}" for i in range(n_rows)], ["Column A", "Column B"], marks)))
    return d, analyse(d)


def deps(
    engines: Any, settings: Settings, queue: Queue, store: MemStore, gateway: CountingClassifier
) -> IngestDeps:
    """The classifier is off by default (ADR 0035); most job tests are about what it does, so it is on."""
    role = DbRole.GLOBAL if queue is Queue.GLOBAL else DbRole.TENANT
    on = settings.model_copy(update={"classify_enabled": True})
    return IngestDeps(queue, engines[role], gateway, store, on)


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
