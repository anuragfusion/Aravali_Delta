"""Shared pieces for the release tests (Phase G2c): halt a source with REAL engine calls, then decide it.

Documents are synthetic (`table_document`'s rows, "Row 7", "Column A"); nothing here is appetite content.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

import core.chunking.pipeline as pipeline_mod
import core.ingest as ingest_mod
from core.chunking.document import analyse
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import IngestDeps, run_ingest
from core.models.runs import Queue
from tests.factories import make_carrier, make_source, make_tenant
from tests.fakes import FakeLitellm, make_app, service_token, token_for
from tests.ingest_helpers import (
    BLUE,  # noqa: F401
    GREEN,
    RED,
    CountingClassifier,
    MemStore,
    Spec,
    deps,
    doc,
    page,
    start_run,
    table_document,
    unsalted,
)

GLOBAL = "GLOBAL"
REVIEWER = "reviewer-1"


class WatchedStore(MemStore):
    """A MemStore that remembers every write: the release path must never write to the store."""

    def __init__(self) -> None:
        super().__init__()
        self.puts: list[tuple[str, str]] = []

    async def put(self, tenant_id: str, key: str, data: bytes) -> None:
        self.puts.append((tenant_id, key))
        await super().put(tenant_id, key, data)


class Enqueued:
    """The fake `app.state.enqueue`: records (run_id, queue) and nothing else."""

    def __init__(self) -> None:
        self.calls: list[tuple[UUID, Queue]] = []

    async def __call__(self, run_id: UUID, queue: Queue) -> None:
        self.calls.append((run_id, Queue(queue)))


def read_pdf_from(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, Any]:
    """read_pdf becomes a lookup: the bytes name a prepared document. Patched where the worker
    imports it (core.ingest) and where the library defines it, so a route that re-derives the diff
    with the same parser sees the same document whichever of the two it imports."""
    table: dict[bytes, Any] = {}
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table[unsalted(data)])
    monkeypatch.setattr(pipeline_mod, "read_pdf", lambda data: table[unsalted(data)])
    return table


def edited_document(n_rows: int = 42, edited: int = 0) -> tuple[Any, Any]:
    """`table_document` with the FIRST `edited` rows changed (one cell colour each)."""
    marks = {(r, c): GREEN for r in range(n_rows) for c in (0, 1)}
    marks |= {(r, 0): RED for r in range(edited)}
    d = doc(page(1, Spec([f"Row {i}" for i in range(n_rows)], ["Column A", "Column B"], marks)))
    return d, analyse(d)


async def q(engines: Any, sql: str, **p: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), p)).all())


async def x(engines: Any, sql: str, **p: Any) -> None:
    """Run a statement that returns no rows, as the service role."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(text(sql), p)


async def one(engines: Any, sql: str, **p: Any) -> Any:
    rows = await q(engines, sql, **p)
    assert len(rows) == 1, rows
    return rows[0]


@dataclass
class Halted:
    """A source halted by a real run: the halted run, its bytes, and the world around it."""

    engines: Any
    settings: Settings
    tenant: str
    source: UUID
    run: UUID
    queue: Queue
    store: WatchedStore
    gw: CountingClassifier
    proposed: dict[str, int]
    live_before: int
    key: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def deps(self) -> IngestDeps:
        return deps(self.engines, self.settings, self.queue, self.store, self.gw)

    async def chunks(self, where: str = "true") -> list[Any]:
        return await q(
            self.engines,
            "SELECT chunk_id, slot_key, state, revision, superseded_by, is_stale,"
            " pending_retire_count, tenant_id FROM chunk_ledger"
            f" WHERE source_id = :s AND {where} ORDER BY slot_key, revision",
            s=self.source,
        )

    async def status(self) -> str:
        return (await one(self.engines, "SELECT status FROM sources_registry WHERE source_id = :s",
                          s=self.source))[0]  # fmt: skip

    async def run_row(self, run_id: UUID | None = None) -> Any:
        return await one(
            self.engines,
            "SELECT outcome, mode, release_of, review_decision, reviewed_by, reviewed_at,"
            " tenant_id, queue, source_id, source_object_key, parser_version, normaliser_version,"
            " proposed_diff FROM ingestion_runs WHERE run_id = :r",
            r=run_id or self.run,
        )

    async def release_runs(self) -> list[Any]:
        return await q(
            self.engines,
            "SELECT run_id FROM ingestion_runs WHERE release_of = :r",
            r=self.run,
        )

    async def audit(self) -> list[Any]:
        return await q(
            self.engines,
            "SELECT actor, action, detail FROM audit_log WHERE detail::text LIKE '%' || :r || '%'"
            " ORDER BY created_at",
            r=str(self.run),
        )


async def halt_a_source(  # noqa: PLR0913 - a test builder: what to halt and how, by name
    engines: Any,
    settings: Settings,
    docs: dict[bytes, Any],
    *,
    scope: str = "global",
    second: tuple[Any, Any] | None = None,
) -> Halted:
    """Ingest v1 (42 rows), then v2 (by default 20 of them edited: far past the 30% limit), which
    halts for real. A tenant halt uses an email source (its authority is carrier_to_agency); its
    chunks are confirmed by hand afterwards so that the tenant has LIVE chunks to halt on."""
    is_global = scope == "global"
    docs[b"v1"], docs[b"v2"] = table_document(), second or edited_document(edited=20)
    queue = Queue.GLOBAL if is_global else Queue.TENANT
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = GLOBAL if is_global else await make_tenant(s)
        carrier = await make_carrier(s)
        source = await make_source(s, tenant, "carrier_site" if is_global else "email", carrier)
    store, gw = WatchedStore(), CountingClassifier()
    d = deps(engines, settings, queue, store, gw)
    first = await start_run(engines, store, tenant=tenant, queue=queue, source=source)
    assert (await run_ingest(d, first)).outcome == "ok"
    if not is_global:  # what a human confirmation does, done by hand: these are the live chunks
        await x(
            engines,
            "UPDATE chunk_ledger SET state = 'live', quarantine_reason = NULL,"
            " confirmed_by = 'reviewer-test', confirmed_at = now() WHERE source_id = :s",
            s=source,
        )
    live = (await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s"
                    " AND state = 'live'", s=source))[0][0]  # fmt: skip
    run = await start_run(engines, store, tenant=tenant, queue=queue, source=source, data=b"v2")
    result = await run_ingest(d, run)
    assert result.outcome == "halted", result
    row = await one(engines, "SELECT proposed_diff FROM ingestion_runs WHERE run_id = :r", r=run)
    return Halted(engines, settings, tenant, source, run, queue, store, gw, row[0], live)


@dataclass
class Api:
    http: httpx.AsyncClient
    app: Any
    enqueued: Enqueued
    settings: Settings

    def reviewer(self, **claims: Any) -> dict[str, str]:
        claims = {"sub": REVIEWER, "role": "fbspl_reviewer"} | claims
        return {"Authorization": "Bearer " + service_token(**claims)}

    def service(self) -> dict[str, str]:
        return {"Authorization": "Bearer " + service_token()}

    def agency(self, tenant: str, **claims: Any) -> dict[str, str]:
        return {"Authorization": "Bearer " + token_for(self.settings, tenant, **claims)}

    async def decide(
        self, run: UUID | str, decision: str = "approve", note: str = "looked at it",
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:  # fmt: skip
        return await self.http.post(
            f"/v1/jobs/{run}/release",
            json={"decision": decision, "note": note},
            headers=self.reviewer() if headers is None else headers,
        )

    async def aclose(self) -> None:
        await self.http.aclose()
        await self.app.state.engine.dispose()
        await self.app.state.service_engine.dispose()


def make_api(settings: Settings, store: MemStore | None = None) -> Api:
    app = make_app(settings, FakeLitellm())
    enqueued = Enqueued()
    app.state.enqueue = enqueued
    app.state.objects = store if store is not None else WatchedStore()
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return Api(http, app, enqueued, settings)


def later(days: int = 2) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


def new_id() -> UUID:
    return uuid4()


async def seed_run(  # noqa: PLR0913 - raw rows for schema tests: every column a check looks at
    engines: Any,
    tenant: str,
    *,
    outcome: str = "halted",
    mode: str = "normal",
    release_of: UUID | None = None,
    reviewed: bool = False,
) -> UUID:
    """One ingestion_runs row, written as the service role. `reviewed` adds a complete approval,
    as an UPDATE after the insert: a row is never inserted already reviewed (0028)."""
    run_id = uuid4()
    queue = "global-ingest" if tenant == GLOBAL else "tenant-ingest"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_object_key,"
                " outcome, mode, release_of, created_at)"
                " VALUES (:r, :t, :q, :tr, 'k', :o, :m, :ro, now())"
            ),
            {"r": run_id, "t": tenant, "q": queue, "tr": uuid4(), "o": outcome, "m": mode,
             "ro": release_of},
        )  # fmt: skip
        if reviewed:
            await s.execute(
                text("UPDATE ingestion_runs SET reviewed_by = 'reviewer-1', reviewed_at = now(),"
                     " review_decision = 'approved' WHERE run_id = :r"), {"r": run_id},
            )  # fmt: skip
    return run_id
