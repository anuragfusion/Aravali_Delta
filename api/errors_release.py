"""Release refusals to HTTP: 404 unknown run, 409 not decidable or drifted, 410 bytes gone."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.models.release import ReleaseError

_STATUS = {"not_found": 404, "not_decidable": 409, "drift": 409, "bytes_gone": 410}


async def _refused(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ReleaseError)
    return JSONResponse({"detail": str(exc), "code": exc.code}, status_code=_STATUS[exc.code])


def register(app: FastAPI) -> None:
    app.add_exception_handler(ReleaseError, _refused)
