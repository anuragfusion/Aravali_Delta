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
    mode: str  # 'normal' | 'rebaseline' | 'release' | 're_enrich' | 'enrich_retry'
    release_of: UUID | None = None
    released_mode: str | None = None  # a release run's: the mode of the halted run it releases

    @property
    def effective_mode(self) -> str:
        """What the run does: its own mode, or for a release the mode of the run it releases."""
        return self.released_mode or self.mode


@dataclass(frozen=True)
class GlobalRunRequest:
    """A service call to ingest one PDF as GLOBAL carrier content: an existing source, or a new
    (url, carrier). No tenant, no object key: the server decides both."""

    pdf: bytes
    source_id: UUID | None = None
    url: str | None = None
    carrier_id: UUID | None = None
    html: bool = False  # set by the fetcher for an html source; the API schema never carries it


@dataclass(frozen=True)
class StartedRun:
    run_id: UUID
    source_id: UUID


class TriggerError(RuntimeError):
    """A trigger refused. `code` picks the HTTP status in api/; the message never holds content."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
