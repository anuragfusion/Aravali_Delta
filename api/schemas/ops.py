"""GET /v1/admin/ops: operational metadata per source. `extra="forbid"` on both sides: a field added
to the query by accident is refused, never selected into the response unnoticed."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Health = Literal[
    "halted", "failing", "review", "no_rows", "rows_dropped", "degraded", "blocked", "pending",
    "unsupported_format", "parked", "no_document", "disabled", "ok",
]  # fmt: skip


class OpsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a tenant in the query is refused (invariant 18)
    status: Health | None = None
    limit: int = Field(200, ge=1, le=1000)
    offset: int = Field(0, ge=0)


class OpsRowOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str
    source_id: UUID
    source_type: str
    carrier_id: UUID | None
    url: str | None  # GLOBAL sources only: a tenant source's URL can name the agency's document
    source_status: str
    consecutive_failures: int
    last_crawled_at: datetime | None
    last_changed_at: datetime | None
    health: Health
    live_chunks: int
    retired_chunks: int
    quarantined_chunks: int
    review_chunks: int  # enrichment failed every retry: a person looks (ADR 0044)
    open_runs: int
    oldest_open_run_at: datetime | None
    last_run_id: UUID | None
    last_run_outcome: str | None
    last_halt_reason: str | None
    last_run_finished_at: datetime | None


class ConflictOut(BaseModel):
    """One question two live statements answer differently (never expected; shown first when not)."""

    model_config = ConfigDict(extra="forbid")
    carrier_id: UUID
    class_label: str | None
    lob_code: str
    jurisdiction_code: str
    appetites: list[str]
    statements: int


class OpsPage(BaseModel):
    items: list[OpsRowOut]
    appetite_conflicts: list[ConflictOut]  # [] is the expected answer
    prose_declared_sources: int  # sources a person declared prose: every escape hatch is counted
