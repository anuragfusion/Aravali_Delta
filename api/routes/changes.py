"""What changed: GET /v1/changes (agency, RLS) and GET /v1/admin/tenants/{tenant_id}/changes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from api.deps.auth import get_service, get_tenant_context
from api.schemas.ingestion import AdminChangePage, ChangePage
from core.changes import ChangeQuery, list_changes
from core.db import plain_session, tenant_session
from core.models.changes import DEFAULT_LIMIT, MAX_LIMIT, parse_carrier_ids, parse_since
from core.models.context import TenantContext

router = APIRouter(prefix="/v1", tags=["changes"])
Ctx = Annotated[TenantContext, Depends(get_tenant_context)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


def agency_query(
    since: str,
    carrier_ids: str | None = None,
    cursor: str | None = None,
    limit: Limit = DEFAULT_LIMIT,
) -> ChangeQuery:
    return ChangeQuery(parse_since(since), parse_carrier_ids(carrier_ids), None, cursor, limit)


def admin_query(
    tenant_id: str,
    since: str,
    carrier_ids: str | None = None,
    cursor: str | None = None,
    limit: Limit = DEFAULT_LIMIT,
) -> ChangeQuery:
    q = agency_query(since, carrier_ids, cursor, limit)
    return ChangeQuery(q.since, q.carrier_ids, tenant_id, cursor, limit)


@router.get("/changes")
async def get_changes(
    request: Request, ctx: Ctx, q: Annotated[ChangeQuery, Depends(agency_query)]
) -> ChangePage:
    async with tenant_session(request.app.state.engine, ctx) as s:
        page = await list_changes(s, q)
    return ChangePage(items=page.items, next_cursor=page.next_cursor)  # type: ignore[arg-type]


@router.get("/admin/tenants/{tenant_id}/changes", dependencies=[Depends(get_service)])
async def get_admin_changes(
    request: Request, q: Annotated[ChangeQuery, Depends(admin_query)]
) -> AdminChangePage:
    async with plain_session(request.app.state.service_engine) as s:
        page = await list_changes(s, q)
    return AdminChangePage(items=page.items, next_cursor=page.next_cursor)  # type: ignore[arg-type]
