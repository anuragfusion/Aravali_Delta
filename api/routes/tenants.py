"""Tenant onboarding and offboarding. Service role only; the procedure lives in core/offboarding.py."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from api.auth.claims import Principal
from api.deps.auth import get_service
from api.schemas.tenants import ConfirmIn, OffboardOut, OnboardIn, OnboardOut
from core import offboarding

router = APIRouter(prefix="/v1/tenants", tags=["tenants"])
Svc = Annotated[Principal, Depends(get_service)]


@router.post("", status_code=201)
async def onboard(body: OnboardIn, request: Request, _: Svc) -> OnboardOut:
    st = request.app.state
    keys = await offboarding.onboard_tenant(
        st.service_engine, st.onboard, body.id, body.name, body.country
    )
    return OnboardOut.of(keys)


@router.delete("/{tenant_id}")
async def offboard(tenant_id: str, body: ConfirmIn, request: Request, who: Svc) -> OffboardOut:
    if body.confirm_id != tenant_id:
        raise HTTPException(400, "confirm_id must repeat the id in the path")
    st = request.app.state
    receipt = await offboarding.offboard_tenant(st.service_engine, st.offboard, tenant_id, who.sub)
    return OffboardOut.of(receipt)
