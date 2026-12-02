"""Tenant-supplied models. HTTP only: every route delegates to core/llm/byo.py."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from api.deps.auth import get_tenant_context
from api.schemas.models import AddModelIn, CatalogOut, CredentialsIn, TenantModelOut
from core.config.tasks import Task
from core.llm import byo
from core.models.context import TenantContext

router = APIRouter(prefix="/v1", tags=["tenant-models"])
Ctx = Annotated[TenantContext, Depends(get_tenant_context)]


def _bc(request: Request) -> byo.ByoContext:
    s = request.app.state
    return byo.ByoContext(s.engine, s.http, s.settings, s.catalog)


Bc = Annotated[byo.ByoContext, Depends(_bc)]


@router.get("/model-catalog")
async def get_catalog(bc: Bc, ctx: Ctx) -> CatalogOut:
    return CatalogOut.of(bc.catalog)


@router.get("/tenant/models")
async def list_models(bc: Bc, ctx: Ctx) -> list[TenantModelOut]:
    return [TenantModelOut.of(r) for r in await byo.byo_list(bc, ctx)]


@router.post("/tenant/models", status_code=201)
async def add_model(body: AddModelIn, bc: Bc, ctx: Ctx) -> TenantModelOut:
    req = byo.AddModel(body.task, body.catalog_id, body.label, body.to_credentials(), body.activate)
    return TenantModelOut.of(await byo.byo_add(bc, ctx, req))


@router.post("/tenant/models/deactivate", status_code=204)
async def deactivate(task: Task, bc: Bc, ctx: Ctx) -> Response:
    await byo.byo_deactivate(bc, ctx, task)
    return Response(status_code=204)


@router.post("/tenant/models/{model_id}/activate", status_code=204)
async def activate(model_id: UUID, bc: Bc, ctx: Ctx) -> Response:
    await byo.byo_activate(bc, ctx, model_id)
    return Response(status_code=204)


@router.put("/tenant/models/{model_id}/key", status_code=204)
async def replace_key(model_id: UUID, body: CredentialsIn, bc: Bc, ctx: Ctx) -> Response:
    await byo.byo_replace_key(bc, ctx, model_id, body.to_credentials())
    return Response(status_code=204)


@router.delete("/tenant/models/{model_id}", status_code=204)
async def remove(model_id: UUID, bc: Bc, ctx: Ctx) -> Response:
    await byo.byo_remove(bc, ctx, model_id)
    return Response(status_code=204)
