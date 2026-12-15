"""POST /v1/retrieve and the appetite read (docs/03). No tenant field exists in any request model
(invariant 18); unknown fields are refused, not dropped."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.schemas.evidence import AuthorityOut, CitationOut, PlacementNoteOut, level_of
from api.schemas.resolution import ResolutionOut
from core.models.resolve import Resolution
from core.models.search import Hit
from core.retrieval.unconfirmed import Unconfirmed
from core.retrieve_all import Resolved, Retrieved, RetrieveRequest, placement_note

_STATE = "^[A-Z]{2}-[A-Z0-9]{2,3}$"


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
    include_unconfirmed: bool = False
    # ADR 0063: "topic" returns the chunks of guides naming no states in `chunks`, ranked with the
    # matches, each labelled by `jurisdiction_match`; `unstated_chunks` is then empty. Default: today's.
    order: Literal["state", "topic"] = "state"

    def to_request(self) -> RetrieveRequest:
        f = self.filters
        return RetrieveRequest(
            self.query, tuple(f.jurisdictions), tuple(f.carrier_ids), tuple(f.lob_codes),
            f.class_label, tuple(f.class_codes), self.k, self.include_global, self.as_of,
            include_unconfirmed=self.include_unconfirmed, order=self.order,
        )  # fmt: skip


class ChunkOut(BaseModel):
    chunk_id: UUID
    text: str
    score: float
    authority: AuthorityOut
    citation: CitationOut
    scope: str
    placement: PlacementNoteOut  # required: why this chunk's carrier was, or was not, placed
    # ADR 0055: how it meets the asked states: stated | excluded | not_in_exclusion_list | unstated, or
    # null when no state was asked. "excluded" names the state as an exception and NEVER means it applies.
    jurisdiction_match: str | None

    @classmethod
    def of(cls, h: Hit, res: Resolution) -> "ChunkOut":
        return cls(
            placement=PlacementNoteOut.of(placement_note(str(h.carrier_id) if h.carrier_id else None, res)),
            chunk_id=h.chunk_id, text=h.text, score=h.score, scope=h.scope,
            authority=AuthorityOut(level=level_of(h.authority_type), kind=h.authority_type, rank=h.authority_rank),
            citation=CitationOut.of(h), jurisdiction_match=h.jurisdiction_match,
        )  # fmt: skip


class UnconfirmedChunkOut(ChunkOut):
    """Text from a guide that names no state (ADR 0059). Its own list, never mixed into `chunks`: the
    caller must show that the state is not confirmed."""

    jurisdiction_status: Literal["not_established"] = "not_established"
    jurisdiction_reason: Literal["guide_names_no_states"] = "guide_names_no_states"
    not_established_for: list[str]

    @classmethod
    def mark(cls, u: Unconfirmed, res: Resolution) -> "UnconfirmedChunkOut":
        chunk = ChunkOut.of(u.hit, res)
        return cls(**dict(chunk), not_established_for=list(u.not_established_for))


class RetrieveOut(BaseModel):
    trace_id: str
    cache_token: str
    chunks: list[ChunkOut]
    unconfirmed_chunks: list[UnconfirmedChunkOut]  # empty unless `include_unconfirmed` was sent
    # ADR 0052: the requested carriers' chunks whose guide names no states. Never a match for the
    # requested jurisdictions and never a verdict's basis: context, not confirmed for them.
    unstated_chunks: list[ChunkOut]
    resolution: ResolutionOut
    timings_ms: dict[str, float]

    @classmethod
    def of(cls, r: Retrieved, trace_id: str) -> "RetrieveOut":
        res = r.resolved.resolution
        return cls(
            trace_id=trace_id, cache_token=r.resolved.cache_token,
            chunks=[ChunkOut.of(h, res) for h in r.result.hits],
            unconfirmed_chunks=[UnconfirmedChunkOut.mark(u, res) for u in r.unconfirmed],
            unstated_chunks=[ChunkOut.of(h, res) for h in r.result.unstated],
            resolution=resolution_of(r.resolved),
            timings_ms=r.resolved.timings_ms,
        )  # fmt: skip


def resolution_of(r: Resolved) -> ResolutionOut:
    return ResolutionOut.of(r.resolution, r.jurisdiction_basis, r.evidence)
