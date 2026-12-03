"""A plumbing probe, not an ingestion job. Phase B replaces it with the real pipeline.

It proves the three Phase A promises end to end: the payload is a run id and nothing else, scope
is read from Postgres and checked in BOTH directions, and the trace id reaches the gateway and
the spend row.
"""

from typing import Any
from uuid import UUID

from core.db import plain_session
from core.db.repositories.runs import fetch_run_scope, touch_run_outcome
from core.models.context import CallScope
from core.models.runs import ScopeError, check_run_scope
from core.observability.trace import bind_trace
from worker.resources import WorkerResources, session_for


async def noop_job(ctx: dict[str, Any], run_id: str) -> str:
    res: WorkerResources = ctx["res"]
    async with plain_session(res.engine) as session:
        run = await fetch_run_scope(session, UUID(run_id))
    if run is None:
        raise ScopeError(f"run {run_id} not found")
    check_run_scope(res.queue, run)  # fails closed: wrong queue, or tenant missing/present
    bind_trace(str(run.trace_id), run.tenant_id)
    await res.gateway.llm_embed(["noop"], CallScope(run.tenant_id, str(run.trace_id)))
    async with session_for(res.engine, res.queue, run.tenant_id) as session:
        await touch_run_outcome(session, run.run_id, "noop")
    return "noop"
