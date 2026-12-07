"""POST /v1/ingest/global bodies. No tenant field exists (invariant 18); the object key is never accepted."""

from typing import Self
from uuid import UUID

from pydantic import Base64Bytes, BaseModel, ConfigDict, model_validator

from core.models.runs import GlobalRunRequest, StartedRun


class GlobalIngestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: UUID | None = None
    url: str | None = None
    carrier_id: UUID | None = None
    pdf_base64: Base64Bytes

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        by_id = self.source_id is not None
        by_url = self.url is not None and self.carrier_id is not None
        if by_id == by_url or (by_id and (self.url or self.carrier_id)):
            raise ValueError("give either source_id, or url with carrier_id")
        return self

    def to_request(self) -> GlobalRunRequest:
        return GlobalRunRequest(self.pdf_base64, self.source_id, self.url, self.carrier_id)


class StartedOut(BaseModel):
    run_id: UUID
    source_id: UUID
    status: str = "queued"

    @classmethod
    def of(cls, run: StartedRun) -> Self:
        return cls(run_id=run.run_id, source_id=run.source_id)
