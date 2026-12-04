"""GLOBAL and the tenant's own scope, searched in parallel and merged (docs/06).

Never one query over a union: each scope is its own query in its own transaction, so the scope
filter sits inside the index scan and a tenant's context cannot leak into the other query. Row-level
security is the boundary underneath: it already shows an agency GLOBAL rows and its own, and no one
else's.
"""

import asyncio
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from core.config.settings import Settings
from core.db import tenant_session
from core.db.repositories import search
from core.db.repositories.search import Probe
from core.models.context import GLOBAL, CallScope, TenantContext
from core.models.search import Hit, SearchResult
from core.retrieval.hybrid import Fused, hybrid_search
from core.retrieval.timing import Timer


class Embedder(Protocol):
    """All retrieval may ask of the gateway. The real gateway also extracts and classifies; typing
    the dependency this narrowly makes a call to those a type error, not a review comment."""

    async def llm_embed(self, texts: list[str], scope: CallScope) -> list[list[float]]: ...


@dataclass(frozen=True)
class RetrievalDeps:
    engine: AsyncEngine
    gateway: Embedder

    settings: Settings


async def _one_scope(
    deps: RetrievalDeps, ctx: TenantContext, q: Probe, scope: str, timer: Timer
) -> list[tuple[str, Fused]]:
    label = "global" if scope == GLOBAL else "tenant"
    async with tenant_session(deps.engine, ctx) as session:
        fused = await hybrid_search(session, q, scope, deps.settings, timer)
    return [(label, f) for f in fused]


# VERIFY: scopes merge by fused score, ties by authority rank; Phase F resolves authority (docs/verify.md)
async def search_scopes(
    deps: RetrievalDeps, ctx: TenantContext, q: Probe, k: int, include_global: bool = True
) -> SearchResult:
    timer = Timer()
    scopes = ([GLOBAL] if include_global else []) + [ctx.tenant_id]
    with timer.stage("search"):
        parts = await asyncio.gather(*(_one_scope(deps, ctx, q, s, timer) for s in scopes))
    # Each scope's scores come from the same formula, so they can be compared; the authority rank
    # breaks a tie and the id makes the order reproducible. Resolution (Phase F) decides authority.
    merged = sorted((m for part in parts for m in part), key=lambda m: -m[1].score)
    ids = [f.chunk_id for _, f in merged[: k * 2]]  # headroom for a chunk retired since indexing
    with timer.stage("fetch"):
        async with tenant_session(deps.engine, ctx) as session:
            rows = await search.fetch_chunks(session, ids)
    hits = _hits(merged, rows)
    return SearchResult(tuple(hits[:k]), dict(timer.ms))


def _hits(merged: list[tuple[str, Fused]], rows: dict[UUID, Hit]) -> list[Hit]:
    out = []
    for label, f in merged:
        row = rows.get(f.chunk_id)
        if row is None:  # no longer live in the ledger: never served
            continue
        out.append(
            Hit(f.chunk_id, label, f.score, f.dense_rank, f.lexical_rank, row.text, row.display_path,
                row.source_id, row.document_id, row.page_start, row.authority_type,
                row.authority_rank, row.jurisdiction_mode, row.jurisdictions, row.licence_status,
                row.appointment_status)
        )  # fmt: skip
    return sorted(out, key=lambda h: (-h.score, -h.authority_rank, str(h.chunk_id)))
