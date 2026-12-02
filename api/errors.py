"""Domain errors to HTTP. The messages already name fields and causes, never secret values."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.llm.errors import (
    ByoError,
    GatewayError,
    InvalidCredentialsError,
    ModelLimitError,
    ModelNotFoundError,
    ProviderRejectedError,
    UnknownCatalogEntryError,
)

_STATUS: dict[type[Exception], int] = {
    InvalidCredentialsError: 422,
    UnknownCatalogEntryError: 422,
    ProviderRejectedError: 422,
    ModelLimitError: 409,
    ModelNotFoundError: 404,
}


async def _byo(_: Request, exc: Exception) -> JSONResponse:
    status = next((s for t, s in _STATUS.items() if isinstance(exc, t)), 400)
    return JSONResponse({"detail": str(exc)}, status_code=status)


async def _gateway(_: Request, exc: Exception) -> JSONResponse:
    # The model service is unreachable or erroring: our dependency, not the caller's input.
    return JSONResponse({"detail": "the model service is unavailable, try again"}, status_code=502)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ByoError, _byo)
    app.add_exception_handler(GatewayError, _gateway)
