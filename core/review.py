"""Reviewer use cases. A module, not a package: it only opens a transaction and maps a status."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from core.config.settings import Settings
from core.db import tenant_session
from core.db.repositories import review
from core.db.repositories.review import ConfirmVector
from core.db.repositories.spend import insert_spend
from core.db.repositories.vectors import vector_literal
from core.enrichment.embed import embedding_identity, embedding_text
from core.enrichment.tier1_structural import lexical_text
from core.llm.client import CallScope, LlmGateway
from core.models.context import TenantContext
from core.models.review import ReviewItem, ReviewRefused
from core.models.spend import SpendRecord

Transition = Callable[[AsyncSession, UUID, str], Awaitable[str]]


async def review_queue(engine: AsyncEngine, ctx: TenantContext) -> list[ReviewItem]:
    async with tenant_session(engine, ctx) as session:
        return await review.fetch_review_queue(session)


async def _apply(
    engine: AsyncEngine, ctx: TenantContext, fn: Transition, chunk_id: UUID, reviewer: str
) -> None:
    async with tenant_session(engine, ctx) as session:
        status = await fn(session, chunk_id, reviewer)
    if status != "ok":
        raise ReviewRefused(status)


@dataclass(frozen=True)
class Embedder:
    """What confirming needs to make a vector: a gateway and the embedding identity to record."""

    gateway: Any
    model: str
    version: str


def build_embedder(engine: AsyncEngine, settings: Settings, http: httpx.AsyncClient) -> Embedder:
    """A gateway for a reviewer's request, recording spend under the reviewer's own tenant."""

    async def sink(rec: SpendRecord) -> None:
        async with tenant_session(engine, TenantContext(rec.tenant_id)) as session:
            await insert_spend(session, rec)

    identity = embedding_identity(settings)
    return Embedder(LlmGateway(settings, http, sink), identity.model, identity.version)


# VERIFY: confirming needs the embedding service; while it is down nothing is confirmed (docs/verify.md)
async def confirm_chunk(
    engine: AsyncEngine, ctx: TenantContext, chunk_id: UUID, by: str, embedder: Embedder
) -> None:
    """Embed, then confirm and write the vector in ONE database call. If the embedding fails,
    nothing is confirmed: a confirmed chunk with no vector would be live and invisible, and the
    answer would silently fall back to a published guide (ADR 0022)."""
    async with tenant_session(engine, ctx) as session:
        found = await review.fetch_confirm_input(session, chunk_id)
    if found is None:
        raise ReviewRefused("not_found")
    path, body, awaiting = found
    if not awaiting:
        raise ReviewRefused(
            "wrong_state"
        )  # no embedding is paid for a chunk that cannot be confirmed
    (vector,) = await embedder.gateway.llm_embed(
        [embedding_text(path, body)], CallScope(ctx.tenant_id, str(uuid4()))
    )
    cv = ConfirmVector(
        vector_literal(vector), embedder.model, embedder.version, lexical_text(path, body)
    )

    async def confirm(session: AsyncSession, chunk: UUID, reviewer: str) -> str:
        return await review.touch_confirm_chunk(session, chunk, reviewer, cv)

    await _apply(engine, ctx, confirm, chunk_id, by)


async def reject_chunk(engine: AsyncEngine, ctx: TenantContext, chunk_id: UUID, by: str) -> None:
    await _apply(engine, ctx, review.touch_reject_chunk, chunk_id, by)
