"""Responses of the Phase G2c read endpoints. Never a storage key, a hash or more than a preview of
chunk text."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from api.schemas.evidence import PlacementNoteOut
from core.models.search import NOT_EVALUATED
from core.rederive import SAMPLE, ChunkRef, Rederived


class DocumentOut(BaseModel):
    document_id: UUID
    source_id: UUID
    carrier_id: UUID | None
    revision: int
    fetched_at: datetime
    effective_date: date | None
    superseded_by: UUID | None
    can_express_decline: bool | None
    chunk_counts: dict[str, int]

    @classmethod
    def of(cls, r: dict[str, Any]) -> "DocumentOut":
        counts = {k: r[k] for k in ("live", "retired", "quarantined")}
        return cls(
            **{k: r[k] for k in cls.model_fields if k != "chunk_counts"}, chunk_counts=counts
        )


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    next_cursor: str | None

    @classmethod
    def of(cls, items: list[dict[str, Any]], cursor: str | None) -> "DocumentPage":
        return cls(items=[DocumentOut.of(i) for i in items], next_cursor=cursor)


class ChunkRefOut(BaseModel):
    chunk_id: UUID | None
    stable_path: str
    display_path: str
    text_preview: str

    @classmethod
    def of(cls, c: ChunkRef) -> "ChunkRefOut":
        return cls(**vars(c))


class ReplacedOut(BaseModel):
    old: ChunkRefOut
    new: ChunkRefOut


class DiffOut(BaseModel):
    counts: dict[str, int]
    sample_limit: int
    parser_version: str
    normaliser_version: str
    retired: list[ChunkRefOut]
    added: list[ChunkRefOut]
    replaced: list[ReplacedOut]

    @classmethod
    def of(cls, d: Rederived) -> "DiffOut":
        return cls(
            counts=d.counts,
            sample_limit=SAMPLE,
            parser_version=d.parser_version,
            normaliser_version=d.normaliser_version,
            retired=[ChunkRefOut.of(c) for c in d.retired],
            added=[ChunkRefOut.of(c) for c in d.added],
            replaced=[
                ReplacedOut(old=ChunkRefOut.of(o), new=ChunkRefOut.of(n)) for o, n in d.replaced
            ],
        )


class JobOut(BaseModel):
    run_id: UUID
    tenant_id: str
    source_id: UUID | None
    queue: str
    outcome: str
    halt_reason: str | None
    proposed_diff: dict[str, Any] | None
    parser_version: str | None
    created_at: datetime
    finished_at: datetime | None
    reviewed_by: str | None
    review_decision: Literal["approved", "rejected"] | None

    @classmethod
    def of(cls, r: dict[str, Any]) -> "JobOut":
        return cls(**{k: r[k] for k in cls.model_fields})


class JobDetailOut(JobOut):
    diff: DiffOut | None = None


class JobPage(BaseModel):
    items: list[JobOut]
    next_cursor: str | None

    @classmethod
    def of(cls, items: list[dict[str, Any]], cursor: str | None) -> "JobPage":
        return cls(items=[JobOut.of(i) for i in items], next_cursor=cursor)


class AppetiteSide(BaseModel):
    appetite: str


class Citation(BaseModel):
    source_id: UUID
    document_id: UUID
    page: int | None


class ChangeOut(BaseModel):
    carrier_id: UUID
    lob_code: str
    class_label: str
    jurisdiction_code: str | None
    jurisdiction_mode: str
    before: AppetiteSide | None
    after: AppetiteSide | None
    source_chunk_id: UUID
    document_id: UUID
    changed_at: datetime
    citation: Citation
    # invariant 13: a change is not placement; licence and appointment were never looked at
    placement: PlacementNoteOut = PlacementNoteOut(
        status=NOT_EVALUATED, reason="outside_resolution"
    )


class AdminChangeOut(ChangeOut):
    tenant_id: str


class ChangePage(BaseModel):
    items: list[ChangeOut]
    next_cursor: str | None


class AdminChangePage(BaseModel):
    items: list[AdminChangeOut]
    next_cursor: str | None
