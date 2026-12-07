"""Crawl health: GET /v1/jobs and GET /v1/jobs/{run_id}. Service token only; the POST that
releases a halted run lives in api/routes/release.py."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from api.deps.auth import get_service
from api.schemas.ingestion import DiffOut, JobDetailOut, JobOut, JobPage
from core.changes import list_jobs
from core.db import plain_session
from core.models.changes import DEFAULT_LIMIT, MAX_LIMIT, Listing
from core.rederive import job_detail

router = APIRouter(prefix="/v1/jobs", tags=["jobs"], dependencies=[Depends(get_service)])


@router.get("")
async def get_jobs(
    request: Request,
    source_id: UUID | None = None,
    outcome: Literal["pending", "ok", "noop", "halted", "error"] | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> JobPage:
    async with plain_session(request.app.state.service_engine) as s:
        page = await list_jobs(s, Listing(source_id, None, None, outcome, cursor, limit))
    return JobPage.of(page.items, page.next_cursor)


@router.get("/{run_id}")
async def get_job(run_id: UUID, request: Request) -> JobDetailOut:
    st = request.app.state
    d = await job_detail(st.service_engine, st.objects, st.settings, run_id)
    diff = None if d.diff is None else DiffOut.of(d.diff)
    return JobDetailOut(**JobOut.of(d.row).model_dump(), diff=diff)
