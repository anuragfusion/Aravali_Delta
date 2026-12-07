"""FastAPI app factory. HTTP only: routing, auth, validation, serialisation. No business logic."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from api import errors_ingest, errors_read, errors_release
from api.auth.jwks import JwksCache
from api.errors import register_error_handlers
from api.queue import build_enqueuer
from api.routes import (
    changes,
    documents,
    health,
    ingest,
    jobs,
    models,
    ops,
    release,
    retrieve,
    review,
    tenants,
)
from core.config.catalog import load_catalog
from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine
from core.observability.logging import configure_logging
from core.observability.otel import setup_tracing
from core.observability.trace import bind_trace, clear_trace, parse_trace_id
from core.offboarding_ports import build_onboard_ports, build_ports

TRACE_HEADER = "X-Trace-Id"
STATIC_DIR = Path(__file__).parent / "static"


async def _fetch_jwks(app: FastAPI, settings: Settings) -> dict[str, Any]:
    """The issuer's public key set, over the app's one HTTP client (read lazily: a test replaces it)."""
    res = await app.state.http.get(str(settings.jwks_url), timeout=5.0)
    res.raise_for_status()
    doc: dict[str, Any] = res.json()
    return doc


def _wire_state(
    app: FastAPI, settings: Settings, engine: AsyncEngine, http: httpx.AsyncClient
) -> None:
    app.state.engine = engine
    # the service role never serves an agency request: only the platform routes below use it
    app.state.service_engine = create_engine(settings, DbRole.SERVICE)
    app.state.onboard = build_onboard_ports(settings, http)
    app.state.offboard = build_ports(settings, http)
    app.state.objects = app.state.offboard.objects  # one object store; a test swaps it
    app.state.enqueue = build_enqueuer(settings)  # (run_id, queue); a test swaps it
    app.state.settings = settings
    app.state.http = http
    app.state.jwks = JwksCache(
        lambda: _fetch_jwks(app, settings),
        settings.jwks_cache_seconds,
        settings.jwks_min_refetch_seconds,
        settings.jwks_max_stale_seconds,
    )
    app.state.catalog = load_catalog(settings.model_catalog_path)  # fails fast on a bad file


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_engine(settings, DbRole.API)  # lazy: does not connect until first use
    http = httpx.AsyncClient()  # to the LiteLLM proxy only

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        setup_tracing("aravali-api", settings.otel_endpoint)
        yield
        await http.aclose()
        await engine.dispose()
        await app.state.service_engine.dispose()

    app = FastAPI(title="Aravali", lifespan=lifespan)
    _wire_state(app, settings, engine, http)
    app.include_router(health.router)
    app.include_router(models.router)
    app.include_router(review.router)
    app.include_router(retrieve.router)
    app.include_router(tenants.router)
    for r in (ingest, documents, jobs, changes, release, ops):
        app.include_router(r.router)
    register_error_handlers(app)
    errors_ingest.register(app)
    errors_read.register(app)
    errors_release.register(app)
    app.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")

    @app.middleware("http")
    async def trace_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        trace_id = parse_trace_id(request.headers.get(TRACE_HEADER))
        bind_trace(trace_id)
        try:
            response = await call_next(request)
        finally:
            clear_trace()
        response.headers[TRACE_HEADER] = trace_id
        return response

    return app
