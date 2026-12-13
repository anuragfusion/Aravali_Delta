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


@dataclass(frozen=True)
class QueueEntry:
    """An UNCONFIRMED entry on the latest live document of a GLOBAL source (ADR 0054)."""

    entry_id: UUID
    document_id: UUID
    kind: str
    wording: str
    evidence: str
    page: int
    carrier: str | None  # the source's carrier name; None: the source names no carrier
    url: str | None
    waiting: int  # reader rows on this document not yet usable (rows_no_code + unknown-level rows)
