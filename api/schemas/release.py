"""Request and response of POST /v1/jobs/{run_id}/release."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ReleaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a tenant (or anything else) in the body is refused

    decision: Literal["approve", "reject"]
    note: str


class ReleaseOut(BaseModel):
    release_run_id: UUID
