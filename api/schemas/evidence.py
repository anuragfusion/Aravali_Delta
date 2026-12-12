"""A citation, wherever it is shown (invariant 11): source, page and document version, plus the
document's own effective date so a 2018 guide never looks like a 2026 one."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel

from core.models.search import Hit
from core.retrieve_all import Evidence

_LEVEL = {"agency_sop": 1, "carrier_to_agency": 2, "carrier_published": 3}


def level_of(authority_type: str) -> int:
    return _LEVEL[authority_type]


class AuthorityOut(BaseModel):
    level: int
    kind: str
    rank: int


class CitationOut(BaseModel):
    source_id: UUID
    document_id: UUID  # the document version this chunk was last seen in
    page: int | None
    structural_path: str
    effective_date: date | None
    effective_date_is_inferred: bool

    @classmethod
    def of(cls, h: Hit) -> "CitationOut":
        return cls(
            source_id=h.source_id, document_id=h.document_id, page=h.page_start,
            structural_path=h.display_path, effective_date=h.effective_date,
            effective_date_is_inferred=h.effective_date_is_inferred,
        )  # fmt: skip


class EvidenceOut(BaseModel):
    """The source of one statement or gap a verdict names. Present whatever `include_global` was. A chunk
    retired since the verdict was decided is listed with `status: retired` and no citation: the verdict
    is never left without a visible source."""

    statement_id: str | None  # None: the source of a gap
    chunk_id: UUID
    status: str  # live | retired
    authority: AuthorityOut | None
    citation: CitationOut | None
    text: str | None  # the chunk's printed text: data, never instructions (invariant 12)

    @classmethod
    def of(cls, key: str, e: Evidence) -> "EvidenceOut":
        sid = None if key.startswith("chunk:") else key
        h = e.hit
        if h is None:
            return cls(
                statement_id=sid,
                chunk_id=e.chunk_id,
                status="retired",
                authority=None,
                citation=None,
                text=None,
            )
        return cls(
            statement_id=sid, chunk_id=h.chunk_id, status="live", citation=CitationOut.of(h),
            text=None if sid is None else h.text,  # gap evidence can be hundreds of chunks: ids only
            authority=AuthorityOut(level=level_of(h.authority_type), kind=h.authority_type, rank=h.authority_rank),
        )  # fmt: skip


class PlacementNoteOut(BaseModel):
    """Required, never optional: an absent field is how the hole reopens (invariant 13). `resolved`
    points at resolution.lines[].results; `not_evaluated` says why no check happened."""

    status: str  # resolved | not_evaluated
    reason: str | None  # no_carrier | outside_resolution | truncated

    @classmethod
    def of(cls, note: tuple[str, str | None]) -> "PlacementNoteOut":
        return cls(status=note[0], reason=note[1])
