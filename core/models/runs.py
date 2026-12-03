"""Ingestion run scope. The job payload carries a run id and nothing else (docs/13)."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from core.models.context import GLOBAL


class Queue(StrEnum):
    TENANT = "tenant-ingest"
    GLOBAL = "global-ingest"


class ScopeError(RuntimeError):
    """A job's run row does not match the queue it arrived on. Always fatal."""


@dataclass(frozen=True)
class RunScope:
    run_id: UUID
    tenant_id: str
    queue: Queue
    trace_id: UUID


def check_run_scope(worker_queue: Queue, run: RunScope) -> None:
    """Both directions: a tenant job with no tenant fails, and a global job carrying one fails."""
    if run.queue is not worker_queue:
        raise ScopeError(f"run {run.run_id} is for {run.queue}, worker serves {worker_queue}")
    if worker_queue is Queue.TENANT and run.tenant_id == GLOBAL:
        raise ScopeError(f"run {run.run_id}: tenant-ingest job has no tenant")
    if worker_queue is Queue.GLOBAL and run.tenant_id != GLOBAL:
        raise ScopeError(f"run {run.run_id}: global-ingest job carries a tenant")


@dataclass(frozen=True)
class RunInput:
    """What the run row says about its document. `source_id` is None for a run that is not an
    ingestion of a registered source (the plumbing probe)."""

    source_id: UUID | None
    object_key: str
    mode: str  # 'normal' | 'rebaseline'
