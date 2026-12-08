"""Shared pieces for the Phase G2c read-endpoint tests (documents, jobs, changes).

Everything here is synthetic: obviously fictitious labels, rows built through the factories. No
carrier appetite content is invented (CLAUDE.md section 8).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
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
from tests.factories import make_carrier, make_chunk, make_document, make_source
from tests.fakes import FakeLitellm, make_app, service_token, token_for
from tests.ingest_helpers import GREEN, MemStore, Spec, doc, page, unsalted
from tests.integration.test_route import put
from tests.search_helpers import World

T1 = datetime(2031, 1, 1, tzinfo=UTC)
T2 = datetime(2031, 2, 1, tzinfo=UTC)
T3 = datetime(2031, 3, 1, tzinfo=UTC)
T4 = datetime(2031, 4, 1, tzinfo=UTC)


def bearer(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def agency(settings: Settings, tenant: str, **claims: Any) -> dict[str, str]:
    return bearer(token_for(settings, tenant, **claims))


def svc(**claims: Any) -> dict[str, str]:
    return bearer(service_token(**claims))


@asynccontextmanager
async def read_env(settings: Settings, engines: Any) -> AsyncIterator[dict[str, Any]]:
    """GLOBAL plus agencies a and b (tests/search_helpers.World), the app, and an in-memory object
    store installed as `app.state.objects`."""
    w = await World(engines, settings).build()
    app = make_app(w.settings, FakeLitellm())
    store = MemStore()
    app.state.objects = store
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    try:
        yield {"http": http, "w": w, "app": app, "store": store, "engines": engines,
               "settings": w.settings}  # fmt: skip
    finally:
        await http.aclose()
        await app.state.engine.dispose()
        await app.state.service_engine.dispose()


async def q(engines: Any, sql: str, **p: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), p)).all())


# ---- documents ---------------------------------------------------------------------------------


async def new_document(engines: Any, tenant: str, source: UUID, **cols: Any) -> UUID:
    """A document in `source`; `cols` are extra columns set afterwards (effective_date, ...)."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        d = await make_document(s, tenant, source)
        for col, val in cols.items():
            await s.execute(
                text(f"UPDATE documents SET {col} = :v WHERE document_id = :d"),  # noqa: S608
                {"v": val, "d": d},
            )
    return d


async def new_chunks(engines: Any, tenant: str, source: UUID, document: UUID, **n: int) -> None:
    """`live=2, retired=1, quarantined=1` chunks whose first document is `document`."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for _ in range(n.get("live", 0)):
            await make_chunk(s, tenant, source, document)
        for _ in range(n.get("retired", 0)):
            await make_chunk(s, tenant, source, document, state="retired", retired_at=T1)
        for _ in range(n.get("quarantined", 0)):
            await make_chunk(
                s, tenant, source, document, state="quarantined",
                quarantine_reason="awaiting_human_confirmation",
            )  # fmt: skip


async def new_source(engines: Any, tenant: str, carrier: UUID) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_source(
            s, tenant, "carrier_site" if tenant == "GLOBAL" else "email", carrier
        )


# ---- changes -----------------------------------------------------------------------------------


async def _chunk_pair(
    env: dict[str, Any], who: str, values: tuple[str | None, str | None], at: datetime,
    quarantined: bool,
) -> tuple[Any, Any]:  # fmt: skip
    """The old chunk (retired at `at`) and the new one (first seen at `at`), linked by
    `superseded_by`. Every level-2 chunk starts confirmed (the composite FK: a row's
    source_confirmed equals its chunk's is_confirmed)."""
    before, after = values
    w = env["w"]
    tenant, (source, document) = w.t[who], w.src[who]
    who_confirmed = None if tenant == "GLOBAL" else "reviewer-test"
    base: dict[str, Any] = {"page_start": 2, "confirmed_by": who_confirmed}
    new_over: dict[str, Any] = {**base, "state": "quarantined" if quarantined else "live"}
    if quarantined:
        new_over["quarantine_reason"] = "enrichment_failed"
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        old = new = None
        if before is not None:
            old = await make_chunk(
                s, tenant, source, document, **base, state="retired", retired_at=at
            )
        if after is not None:
            new = await make_chunk(s, tenant, source, document, **new_over)
            await s.execute(
                text("UPDATE chunk_ledger SET first_seen_at = :t WHERE chunk_id = :c"),
                {"t": at, "c": new},
            )
        if old and new:
            await s.execute(
                text("UPDATE chunk_ledger SET superseded_by = :n WHERE chunk_id = :o"),
                {"n": new, "o": old},
            )
    return old, new


async def _unconfirm(engines: Any, chunk: Any) -> None:
    """One transaction: the FK is deferred. The new chunk and its row wait for a human."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE chunk_ledger SET confirmed_by = NULL, confirmed_at = NULL"
                 " WHERE chunk_id = :c"), {"c": chunk},
        )  # fmt: skip
        await s.execute(
            text("UPDATE appetite_rows SET source_confirmed = false WHERE source_chunk_id = :c"),
            {"c": chunk},
        )


async def make_change(  # noqa: PLR0913 - a test builder: every part of one ledger change, by name
    env: dict[str, Any], who: str, *, label: str, before: str | None, after: str | None,
    at: datetime, chunk_state: str = "live", jur: str | None = "US-TX",
) -> dict[str, Any]:  # fmt: skip
    """One change in `who`'s ('a', 'b' or 'g') ledger, as the ledger records it:
    old chunk (retired at `at`, `superseded_by` the new one) with its appetite row = BEFORE,
    new chunk (first seen at `at`) with its appetite row = AFTER.
    before=None: a brand-new row. after=None: a retirement with no successor.
    chunk_state='quarantined': the NEW chunk and its row are quarantined and (for an agency) no human
    confirmed them, which is how a level-2 row waits (invariant 19). `jur=None`: an unknown jurisdiction."""
    w, engines = env["w"], env["engines"]
    tenant, (source, document) = w.t[who], w.src[who]
    quarantined = chunk_state == "quarantined"
    old, new = await _chunk_pair(env, who, (before, after), at, quarantined)
    ids = {"label": label, "document": document, "source": source, "old": old, "new": new}
    for chunk, value in ((old, before), (new, after)):
        if chunk is None:
            continue
        state = "quarantined" if quarantined and chunk == new else "live"
        await put(
            engines, tenant, w.carrier, label=label, appetite=value or "unknown",
            chunk=chunk, state=state, jur=jur,
        )  # fmt: skip
    if quarantined and tenant != "GLOBAL" and new:
        await _unconfirm(engines, new)
    return ids


def appetite_of(side: Any) -> Any:
    """`before` / `after` may be a bare value or an object that carries `appetite`."""
    return side.get("appetite") if isinstance(side, dict) else side


async def get_changes(env: dict[str, Any], headers: dict[str, str], **params: Any) -> Any:
    params.setdefault("since", T1.replace(year=2030).isoformat())
    params.setdefault("carrier_ids", str(env["w"].carrier))
    return await env["http"].get("/v1/changes", params=params, headers=headers)


def by_label(items: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
    return [i for i in items if i["class_label"] == label]


def fresh_label() -> str:
    return f"Fictitious class {uuid4().hex[:8]}"


# ---- jobs --------------------------------------------------------------------------------------


def patch_reader(monkeypatch: pytest.MonkeyPatch) -> dict[bytes, Any]:
    """`read_pdf` becomes a lookup: the bytes name a prepared (document, analysis). Patched where
    the ingest job reads it AND where it is defined, so a re-read of stored bytes by any caller
    that resolves it at call time gets the same document."""
    table: dict[bytes, Any] = {}
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: table[unsalted(data)])
    monkeypatch.setattr(pipeline_mod, "read_pdf", lambda data: table[unsalted(data)])
    return table


def long_table_document(n_rows: int, label_len: int = 400) -> tuple[Any, Any]:
    """Like ingest_helpers.table_document, but each row label is `label_len` characters long, so a
    row chunk's text is longer than the 200-character preview cap."""
    marks = {(r, c): GREEN for r in range(n_rows) for c in (0, 1)}
    labels = [f"Row {i} " + "x" * label_len for i in range(n_rows)]
    d = doc(page(1, Spec(labels, ["Column A", "Column B"], marks)))
    return d, analyse(d)


async def global_source(engines: Any) -> tuple[str, UUID]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source = await make_source(s, "GLOBAL", "carrier_site", carrier)
    return "GLOBAL", source
