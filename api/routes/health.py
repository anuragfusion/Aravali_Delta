from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.db.health import fetch_db_ok

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    # Redis is deliberately not checked: the cache being down degrades latency, not readiness.
    # The "corpus crawled inside its window" check arrives with the crawler (docs/03).
    ok = await fetch_db_ok(request.app.state.engine)
    return JSONResponse({"status": "ready" if ok else "not_ready"}, status_code=200 if ok else 503)
