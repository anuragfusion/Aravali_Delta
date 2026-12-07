"""POST /v1/retrieve and GET /v1/carriers/{id}/appetite. HTTP only: the work is core/retrieve_all.py."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from api.deps.auth import get_tenant_context
from api.schemas.appetite import AppetiteOut
from api.schemas.retrieve import RetrieveIn, RetrieveOut
from core.models.context import TenantContext
from core.observability.trace import current_trace_id
from core.retrieval.scope import RetrievalDeps
from core.retrieve_all import RetrieveRequest, retrieve_resolved
from core.review import build_embedder

router = APIRouter(prefix="/v1", tags=["retrieve"])
Ctx = Annotated[TenantContext, Depends(get_tenant_context)]


def _deps(request: Request) -> RetrievalDeps:
    st = request.app.state
    return RetrievalDeps(
        st.engine, build_embedder(st.engine, st.settings, st.http).gateway, st.settings
    )


@router.post("/retrieve")
async def retrieve(body: RetrieveIn, request: Request, ctx: Ctx) -> RetrieveOut:
    out = await retrieve_resolved(_deps(request), ctx, body.to_request(), current_trace_id() or "")
    return RetrieveOut.of(out, current_trace_id() or "")


@router.get("/carriers/{carrier_id}/appetite")
async def appetite(  # noqa: PLR0913 - a query string is its own list of arguments
    carrier_id: UUID, request: Request, ctx: Ctx, class_label: str,
    jurisdiction: str | None = None, lob: str | None = None, as_of: date | None = None,
) -> AppetiteOut:  # fmt: skip
    req = RetrieveRequest("", tuple([jurisdiction] if jurisdiction else ()), (carrier_id,),
                          tuple([lob] if lob else ()), class_label, as_of=as_of)  # fmt: skip
    return await AppetiteOut.load(request.app.state, ctx, req)
