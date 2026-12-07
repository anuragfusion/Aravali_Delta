"""Start a GLOBAL ingestion run. Service role only; the procedure lives in core/ingest_trigger.py."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from api.auth.claims import Principal
from api.deps.auth import get_service
from api.schemas.ingest import GlobalIngestIn, StartedOut
from core import ingest_trigger

router = APIRouter(prefix="/v1/ingest", tags=["ingest"])
Svc = Annotated[Principal, Depends(get_service)]


@router.post("/global", status_code=202)
async def start_global(body: GlobalIngestIn, request: Request, _: Svc) -> StartedOut:
    st = request.app.state
    run = await ingest_trigger.start_global_run(
        st.service_engine, st.objects, st.enqueue, st.settings, body.to_request()
    )
    return StartedOut.of(run)
