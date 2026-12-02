"""Review queue responses. No request model exists: the actions carry only a path id."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from core.models.review import ReviewItem


class ReviewItemOut(BaseModel):
    id: UUID
    path: str
    text: str
    page: int | None
    would_replace_a_live_chunk: bool
    created_at: datetime

    @classmethod
    def of(cls, i: ReviewItem) -> "ReviewItemOut":
        return cls(
            id=i.chunk_id,
            path=i.display_path,
            text=i.text,
            page=i.page_start,
            would_replace_a_live_chunk=i.would_supersede,
            created_at=i.created_at,
        )
