"""POST /v1/retrieve and the appetite read (docs/03). No tenant field exists in any request model
(invariant 18); unknown fields are refused, not dropped."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.schemas.resolution import ResolutionOut
from core.models.search import Hit
from core.retrieve_all import Resolved, Retrieved, RetrieveRequest

_STATE = "^[A-Z]{2}-[A-Z0-9]{2,3}$"
_LEVEL = {"agency_sop": 1, "carrier_to_agency": 2, "carrier_published": 3}


class FiltersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jurisdictions: list[str] = Field(default_factory=list)
    carrier_ids: list[UUID] = Field(default_factory=list)
    lob_codes: list[str] = Field(default_factory=list)
    class_label: str | None = None
    class_codes: list[str] = Field(default_factory=list)  # reserved: non-empty is a 400
    submission_id: None = None  # reserved: submissions have no producer yet


class RetrieveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    filters: FiltersIn = Field(default_factory=FiltersIn)
    k: int = Field(default=8, ge=1)
    include_global: bool = True
    as_of: date | None = None

    def to_request(self) -> RetrieveRequest:
        f = self.filters
        return RetrieveRequest(
            self.query, tuple(f.jurisdictions), tuple(f.carrier_ids), tuple(f.lob_codes),
            f.class_label, tuple(f.class_codes), self.k, self.include_global, self.as_of,
        )  # fmt: skip


class AuthorityOut(BaseModel):
    level: int
    kind: str
    rank: int


class CitationOut(BaseModel):
    source_id: UUID
    document_id: UUID  # the document version this chunk was last seen in
    page: int | None
    structural_path: str


class ChunkOut(BaseModel):
    chunk_id: UUID
    text: str
    score: float
    authority: AuthorityOut
    citation: CitationOut
    scope: str

    @classmethod
    def of(cls, h: Hit) -> "ChunkOut":
        return cls(
            chunk_id=h.chunk_id, text=h.text, score=h.score, scope=h.scope,
            authority=AuthorityOut(level=_LEVEL[h.authority_type], kind=h.authority_type, rank=h.authority_rank),
            citation=CitationOut(source_id=h.source_id, document_id=h.document_id, page=h.page_start, structural_path=h.display_path),
        )  # fmt: skip


class RetrieveOut(BaseModel):
    trace_id: str
    cache_token: str
    chunks: list[ChunkOut]
    resolution: ResolutionOut
    timings_ms: dict[str, float]

    @classmethod
    def of(cls, r: Retrieved, trace_id: str) -> "RetrieveOut":
        return cls(
            trace_id=trace_id, cache_token=r.resolved.cache_token,
            chunks=[ChunkOut.of(h) for h in r.result.hits],
            resolution=ResolutionOut.of(r.resolved.resolution, r.resolved.jurisdiction_basis),
            timings_ms=r.resolved.timings_ms,
        )  # fmt: skip


def resolution_of(r: Resolved) -> ResolutionOut:
    return ResolutionOut.of(r.resolution, r.jurisdiction_basis)
