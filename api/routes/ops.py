"""GET /v1/admin/ops: every tenant's sources, problems first, operational metadata only. Service token.
It is a view, not an alert: a stuck run shows here, but nothing here tells anyone it is stuck."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from api.deps.auth import get_service
from api.schemas.ops import ConflictOut, OpsPage, OpsQuery, OpsRowOut
from core.db import plain_session
from core.db.repositories.ops import (
    fetch_appetite_conflicts,
    fetch_ops_rows,
    fetch_prose_declared_count,
)

router = APIRouter(prefix="/v1/admin", tags=["ops"], dependencies=[Depends(get_service)])


@router.get("/ops")
async def get_ops(request: Request, q: Annotated[OpsQuery, Query()]) -> OpsPage:
    async with plain_session(request.app.state.service_engine) as s:
        ratio = request.app.state.settings.rows_fell_ratio
        rows = await fetch_ops_rows(s, q.status, q.limit, q.offset, ratio)
        clash = await fetch_appetite_conflicts(s)
        prose = await fetch_prose_declared_count(s)
    return OpsPage(
        items=[OpsRowOut(**r) for r in rows],
        appetite_conflicts=[ConflictOut(**c) for c in clash],
        prose_declared_sources=prose,
    )
