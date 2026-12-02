"""One id, end to end (docs/09): X-Trace-Id -> structlog contextvars -> OTel -> gateway -> spend."""

from contextvars import ContextVar
from uuid import UUID

import structlog

from core.models.ids import uuid7

_trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)


def mint_trace_id() -> str:
    return str(uuid7())


def parse_trace_id(raw: str | None) -> str:
    """A client-supplied id must be a UUID; anything else is replaced, never trusted or logged."""
    if raw:
        try:
            return str(UUID(raw))
        except ValueError:
            pass
    return mint_trace_id()


def current_trace_id() -> str | None:
    return _trace_id.get()


def bind_trace(trace_id: str, tenant_id: str | None = None, source_id: str | None = None) -> None:
    _trace_id.set(trace_id)
    structlog.contextvars.bind_contextvars(
        trace_id=trace_id, tenant_id=tenant_id, source_id=source_id
    )


def clear_trace() -> None:
    _trace_id.set(None)
    structlog.contextvars.clear_contextvars()
