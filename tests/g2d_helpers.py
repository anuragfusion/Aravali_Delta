"""Shared pieces for the G2d trigger tests: an app wired with a recording enqueue and a MemStore."""

import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.models.runs import Queue
from tests.factories import make_carrier, make_source
from tests.fakes import FakeLitellm, make_app, service_token
from tests.ingest_helpers import MemStore

GLOBAL = "GLOBAL"
PDF = b"%PDF-1.7 synthetic bytes for a trigger test"


class RecordingEnqueue:
    """Records (run_id, queue) and, if asked, what the run row looked like at that moment."""

    def __init__(self, engines: Any) -> None:
        self.calls: list[tuple[UUID, Queue]] = []
        self.seen: list[Any] = []  # the run row as another connection saw it when enqueue ran
        self.fail = False
        self._engines = engines

    async def __call__(self, run_id: UUID, queue: Queue) -> None:
        self.calls.append((run_id, queue))
        rows = await q(
            self._engines, "SELECT outcome FROM ingestion_runs WHERE run_id = :r", r=run_id
        )
        self.seen.append(rows)
        if self.fail:
            raise RuntimeError("queue is down")


async def q(engines: Any, sql: str, **p: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), p)).all())


def body(pdf: bytes = PDF, **fields: Any) -> dict[str, Any]:
    return {**fields, "pdf_base64": base64.b64encode(pdf).decode()}


def svc() -> dict[str, str]:
    return {"Authorization": "Bearer " + service_token()}


@asynccontextmanager
async def trigger_env(settings: Settings, engines: Any) -> AsyncIterator[dict[str, Any]]:
    """An app, a GLOBAL carrier and source, a recording enqueue, an in-memory store."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source = await make_source(s, GLOBAL, "carrier_site", carrier)
    app = make_app(settings, FakeLitellm())
    store, enqueue = MemStore(), RecordingEnqueue(engines)
    app.state.objects, app.state.enqueue = store, enqueue
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    try:
        yield {
            "app": app, "http": http, "store": store, "enqueue": enqueue, "engines": engines,
            "carrier": carrier, "source": source,
        }  # fmt: skip
    finally:
        await http.aclose()
        await app.state.engine.dispose()
        await app.state.service_engine.dispose()


async def counts(env: Any) -> tuple[int, int, int, int]:
    """(runs, documents, sources, stored objects): what a refused request must leave unchanged."""
    (r,) = await q(env["engines"], "SELECT count(*) FROM ingestion_runs")
    (d,) = await q(env["engines"], "SELECT count(*) FROM documents")
    (s,) = await q(env["engines"], "SELECT count(*) FROM sources_registry")
    return r[0], d[0], s[0], len(env["store"].objects)
