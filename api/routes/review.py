"""Level-2 review queue. HTTP only: the transitions live in core/review.py and the database."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from api.deps.auth import Reviewer, get_reviewer
from api.schemas.review import ReviewItemOut
from core import review
from core.db import AsyncEngine

router = APIRouter(prefix="/v1/review", tags=["review"])
Rev = Annotated[Reviewer, Depends(get_reviewer)]


def _engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine = request.app.state.engine
    return engine


Eng = Annotated[AsyncEngine, Depends(_engine)]


def _embedder(request: Request) -> review.Embedder:
    st = request.app.state  # the app's one HTTP client: a test replaces it
    return review.build_embedder(st.engine, st.settings, st.http)


@router.get("/chunks")
async def queue(engine: Eng, who: Rev) -> list[ReviewItemOut]:
    return [ReviewItemOut.of(i) for i in await review.review_queue(engine, who.ctx)]


@router.post("/chunks/{chunk_id}/confirm", status_code=204)
async def confirm(chunk_id: UUID, request: Request, engine: Eng, who: Rev) -> Response:
    await review.confirm_chunk(engine, who.ctx, chunk_id, who.name, _embedder(request))
    return Response(status_code=204)


@router.post("/chunks/{chunk_id}/reject", status_code=204)
async def reject(chunk_id: UUID, engine: Eng, who: Rev) -> Response:
    await review.reject_chunk(engine, who.ctx, chunk_id, who.name)
    return Response(status_code=204)
