"""GET /v1/admin/ops: every tenant's sources, problems first, operational metadata only. Service token.
It is a view, not an alert: a stuck run shows here, but nothing here tells anyone it is stuck."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from api.deps.auth import get_service
from api.schemas.ops import OpsPage, OpsQuery, OpsRowOut
from core.db import plain_session
from core.db.repositories.ops import fetch_ops_rows

router = APIRouter(prefix="/v1/admin", tags=["ops"], dependencies=[Depends(get_service)])


@router.get("/ops")
async def get_ops(request: Request, q: Annotated[OpsQuery, Query()]) -> OpsPage:
    async with plain_session(request.app.state.service_engine) as s:
        rows = await fetch_ops_rows(s, q.status, q.limit, q.offset)
    return OpsPage(items=[OpsRowOut(**r) for r in rows])
