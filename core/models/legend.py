"""A stored legend or heading entry (ADR 0050). `level` is None until a named human confirms it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class StoredLegendEntry:
    entry_id: UUID
    document_id: UUID
    page: int
    kind: str
    mark: str | None
    mark_is_hint: bool
    wording: str
    evidence: str
    level: str | None
    confirmed_by: str | None
    confirmed_at: datetime | None
    code: str | None = None  # the confirmed line-of-business code of a kind 'lob' entry
