from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.db.health import fetch_db_ok, fetch_empty_reference_tables

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    # Redis is deliberately not checked: the cache being down degrades latency, not readiness.
    # The "corpus crawled inside its window" check arrives with the crawler (docs/03).
    engine = request.app.state.engine
    if not await fetch_db_ok(engine):
        return JSONResponse({"status": "not_ready"}, status_code=503)
    # Migrated but never seeded: the first real ingest would die on a foreign key.
    empty = await fetch_empty_reference_tables(engine)
    if empty:
        body = {"status": "not_ready", "empty_reference_tables": empty, "hint": "run `make seed`"}
        return JSONResponse(body, status_code=503)
    return JSONResponse({"status": "ready"})
