"""Exception handlers for the ingest trigger: a refusal code to a status and a fixed message."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.models.runs import TriggerError

_STATUS = {
    "too_large": 413,
    "not_pdf": 422,
    "too_many_pages": 422,
    "source_not_found": 404,
    "carrier_not_found": 404,
    "source_busy": 409,
    "carrier_mismatch": 409,
    "enqueue_failed": 503,
}


async def _trigger(_: Request, exc: Exception) -> JSONResponse:
    code = exc.code if isinstance(exc, TriggerError) else ""
    return JSONResponse({"detail": str(exc), "code": code}, status_code=_STATUS.get(code, 400))


def register(app: FastAPI) -> None:
    app.add_exception_handler(TriggerError, _trigger)
