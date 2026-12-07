"""Exception handlers for the Phase G2c read routes; `register` is called by create_app."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.models.changes import ReadRequestError
from core.rederive import BytesGone, RunNotFound


async def _bad_request(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=400)


async def _not_found(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "no such run"}, status_code=404)


async def _gone(_: Request, exc: Exception) -> JSONResponse:
    # the stored bytes expired or were purged; the diff is never re-fetched from the source
    return JSONResponse(
        {"detail": "the stored document is gone, so the diff cannot be re-derived"}, status_code=410
    )


def register(app: FastAPI) -> None:
    app.add_exception_handler(ReadRequestError, _bad_request)
    app.add_exception_handler(RunNotFound, _not_found)
    app.add_exception_handler(BytesGone, _gone)
