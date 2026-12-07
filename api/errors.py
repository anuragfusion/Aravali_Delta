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
from core.models.review import ReviewRefused
from core.retrieve_all import ClassCodesNotSupportedError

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


_REVIEW = {
    "not_found": (404, "no such item for this agency"),
    "wrong_state": (409, "this item is not waiting for review"),
    "no_mode": (409, "this item has no jurisdiction yet, so it cannot go live"),
    "no_reviewer": (403, "the reviewer is not identified"),
    "no_scope": (409, "this item has no scope decision yet, so it cannot go live"),
    "no_vector": (503, "no embedding was produced, so nothing was confirmed"),
}


async def _review(_: Request, exc: Exception) -> JSONResponse:
    code, message = _REVIEW.get(getattr(exc, "status", ""), (400, "review refused"))
    return JSONResponse({"detail": message}, status_code=code)


async def _gateway(_: Request, exc: Exception) -> JSONResponse:
    # The model service is unreachable or erroring: our dependency, not the caller's input.
    return JSONResponse({"detail": "the model service is unavailable, try again"}, status_code=502)


async def _class_codes(_: Request, exc: Exception) -> JSONResponse:
    # reserved, never answered empty: an empty answer would read as a coverage gap (ADR 0029 item 2)
    return JSONResponse({"detail": str(exc)}, status_code=400)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ClassCodesNotSupportedError, _class_codes)
    app.add_exception_handler(ByoError, _byo)
    app.add_exception_handler(GatewayError, _gateway)
    app.add_exception_handler(ReviewRefused, _review)
