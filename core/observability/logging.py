"""structlog: every line carries trace_id, tenant_id, source_id. Never chunk text or PII at INFO+."""

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

# Keys that must never reach a log line at INFO or above (docs/09).
SENSITIVE_KEYS = frozenset(
    {"text", "chunk_text", "prompt", "embedding", "embeddings", "client_pii"}
)
_INFO_AND_ABOVE = {"info", "warning", "error", "critical"}


def _ensure_context_keys(
    _: Any, __: str, event: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in ("trace_id", "tenant_id", "source_id"):
        event.setdefault(key, None)
    return event


def _redact_sensitive(
    _: Any, method: str, event: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    if method in _INFO_AND_ABOVE:
        for key in SENSITIVE_KEYS & event.keys():
            event[key] = "[redacted]"
    return event


def configure_logging(level: int = logging.INFO, *, json: bool = True) -> None:
    renderer: Any = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _ensure_context_keys,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_sensitive,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=False,
    )
