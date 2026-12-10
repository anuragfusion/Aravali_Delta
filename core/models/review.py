"""Reviewer-path types. A refusal carries the function's status so callers answer precisely."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

REFUSALS = {"not_found", "wrong_state", "no_mode", "no_reviewer", "slot_taken"}


class ReviewRefused(Exception):
    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


@dataclass(frozen=True)
class ReviewItem:
    chunk_id: UUID
    source_id: UUID
    display_path: str
    text: str
    page_start: int | None
    would_supersede: bool  # a live chunk occupies the slot and would be retired on confirm
    created_at: datetime


@dataclass(frozen=True)
class EdgeItem:
    edge_id: UUID
    from_name: str
    to_name: str
    relation: str
    confidence: float
    source: str
