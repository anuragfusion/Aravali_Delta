"""Release of a halted run: a person's decision. HTTP only; the procedure is core/release.py."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from api.auth.claims import Principal
from api.deps.auth import get_fbspl_reviewer
from api.schemas.release import ReleaseIn, ReleaseOut
from core import release

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])
Reviewer = Annotated[Principal, Depends(get_fbspl_reviewer)]


@router.post("/{run_id}/release", status_code=202, response_model=ReleaseOut | None)
async def decide(
    run_id: UUID, body: ReleaseIn, request: Request, who: Reviewer
) -> ReleaseOut | Response:
    st = request.app.state
    done = await release.decide(
        st.service_engine, st.objects, st.settings, st.enqueue,
        run_id=run_id, decision=body.decision, actor=who.sub, note=body.note,
    )  # fmt: skip
    return Response(status_code=200) if done is None else ReleaseOut(release_run_id=done)
