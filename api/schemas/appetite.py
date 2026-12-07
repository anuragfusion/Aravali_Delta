"""GET /v1/carriers/{id}/appetite: the same `resolution` object as /v1/retrieve, plus the structured
rows and their citations (docs/03). No vector search."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel

from api.schemas.evidence import PlacementNoteOut
from api.schemas.resolution import ResolutionOut
from core.models.context import TenantContext
from core.retrieval.route import StructuredQuery, answer_structured
from core.retrieve_all import RetrieveRequest, placement_note, resolve_request


class RowOut(BaseModel):
    relation: str  # matched | unscoped | excluded
    class_label: str
    lob_code: str
    appetite: str
    jurisdiction_code: str | None
    scope: str
    authority_type: str
    confidence: float | None
    page: int | None
    source_chunk_id: UUID
    document_id: UUID | None
    jurisdiction_exclusions: list[str]
    placement: PlacementNoteOut  # required, as on a chunk


class AppetiteOut(BaseModel):
    resolution: ResolutionOut
    rows: list[RowOut]
    cache_token: str

    @classmethod
    async def load(cls, state: Any, ctx: TenantContext, req: RetrieveRequest) -> "AppetiteOut":
        r = await resolve_request(state.engine, state.settings, ctx, req)
        (carrier,) = req.carrier_ids
        q = StructuredQuery(
            carrier,
            str(req.class_label),
            req.jurisdictions,
            (req.lob_codes or (None,))[0],
            req.as_of,
        )
        a = await answer_structured(state.engine, ctx, q)
        rows = (
            [("matched", x) for x in a.matched]
            + [("unscoped", x) for x in a.unscoped]
            + [("excluded", x) for x in a.excluded]
        )
        note = PlacementNoteOut.of(placement_note(str(carrier), r.resolution))
        return cls(
            resolution=ResolutionOut.of(r.resolution, r.jurisdiction_basis, r.evidence),
            cache_token=r.cache_token,
            rows=[
                RowOut(
                    relation=rel, class_label=x.class_label, lob_code=x.lob_code, appetite=x.appetite,
                    jurisdiction_code=x.jurisdiction_code, scope=x.scope, authority_type=x.authority_type,
                    confidence=x.confidence, page=x.page_start, source_chunk_id=x.source_chunk_id,
                    document_id=x.document_id, jurisdiction_exclusions=list(x.jurisdiction_exclusions), placement=note,
                )
                for rel, x in rows
            ],
        )  # fmt: skip
