"""Reviewer use cases. A module, not a package: it only opens a transaction and maps a status."""

from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from core.db import tenant_session
from core.db.repositories import review
from core.models.context import TenantContext
from core.models.review import ReviewItem, ReviewRefused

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


async def confirm_chunk(engine: AsyncEngine, ctx: TenantContext, chunk_id: UUID, by: str) -> None:
    await _apply(engine, ctx, review.touch_confirm_chunk, chunk_id, by)


async def reject_chunk(engine: AsyncEngine, ctx: TenantContext, chunk_id: UUID, by: str) -> None:
    await _apply(engine, ctx, review.touch_reject_chunk, chunk_id, by)
