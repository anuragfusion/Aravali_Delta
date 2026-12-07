"""The document ledger: GET /v1/documents (agency, RLS) and GET /v1/admin/tenants/{tenant_id}/documents (service)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from api.deps.auth import get_service, get_tenant_context
from api.schemas.ingestion import DocumentPage
from core.changes import list_documents, list_documents_for
from core.db import plain_session
from core.models.changes import DEFAULT_LIMIT, MAX_LIMIT, Listing
from core.models.context import TenantContext

router = APIRouter(prefix="/v1", tags=["documents"])
Ctx = Annotated[TenantContext, Depends(get_tenant_context)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


def agency_listing(
    source_id: UUID | None = None,
    carrier_id: UUID | None = None,
    cursor: str | None = None,
    limit: Limit = DEFAULT_LIMIT,
) -> Listing:
    return Listing(source_id, carrier_id, None, None, cursor, limit)


def admin_listing(
    tenant_id: str,
    source_id: UUID | None = None,
    carrier_id: UUID | None = None,
    cursor: str | None = None,
    limit: Limit = DEFAULT_LIMIT,
) -> Listing:
    return Listing(source_id, carrier_id, tenant_id, None, cursor, limit)


@router.get("/documents")
async def get_documents(
    request: Request, ctx: Ctx, q: Annotated[Listing, Depends(agency_listing)]
) -> DocumentPage:
    st = request.app.state
    page = await list_documents_for(st.engine, st.service_engine, ctx, q)
    return DocumentPage.of(page.items, page.next_cursor)


@router.get("/admin/tenants/{tenant_id}/documents", dependencies=[Depends(get_service)])
async def get_admin_documents(
    request: Request, q: Annotated[Listing, Depends(admin_listing)]
) -> DocumentPage:
    async with plain_session(request.app.state.service_engine) as s:
        page = await list_documents(s, q)
    return DocumentPage.of(page.items, page.next_cursor)
