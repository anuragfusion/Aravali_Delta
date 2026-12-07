"""A citation, wherever it is shown (invariant 11): source, page and document version, plus the
document's own effective date so a 2018 guide never looks like a 2026 one."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel

from core.models.search import Hit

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
    """The source of one statement a verdict names. Present whatever `include_global` was."""

    statement_id: str
    chunk_id: UUID
    authority: AuthorityOut
    citation: CitationOut

    @classmethod
    def of(cls, statement_id: str, h: Hit) -> "EvidenceOut":
        return cls(
            statement_id=statement_id, chunk_id=h.chunk_id, citation=CitationOut.of(h),
            authority=AuthorityOut(level=level_of(h.authority_type), kind=h.authority_type, rank=h.authority_rank),
        )  # fmt: skip
