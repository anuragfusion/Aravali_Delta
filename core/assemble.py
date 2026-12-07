"""Builds resolution's input bundle (docs/07 "Assembling the bundle"). Exact-key, batched queries in
one tenant session: it is neither a route (20-line rule) nor resolution (no IO). Nothing here comes
from retrieval, and nothing is filled in: a state the tenant is not licensed in is simply absent."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from core.db import AsyncEngine, tenant_session
from core.db.repositories import resolution_inputs as q
from core.models.context import TenantContext
from core.models.resolution import Bundle
from core.resolution.multistate import choose_jurisdictions


@dataclass(frozen=True)
class AssembleRequest:
    carrier_ids: tuple[UUID, ...]
    jurisdictions: tuple[str, ...]  # empty: the tenant's licensed set, and the bundle says so
    lob_code: str
    class_label: str | None
    as_of: date | None = None


# VERIFY: `paper` is not assembled: no producer fills carrier_jurisdiction_status.admitted, so placement
# reports `unknown`, never `admitted` (docs/verify.md).
async def assemble(engine: AsyncEngine, ctx: TenantContext, req: AssembleRequest) -> Bundle:
    on = req.as_of or date.today()
    async with tenant_session(engine, ctx) as s:
        await q.require_request_role(s)
        juris, basis = choose_jurisdictions(
            req.jurisdictions, await q.fetch_licensed_jurisdictions(s, on)
        )
        if not juris or not req.carrier_ids:
            return Bundle(juris, basis, (), (), (), (), ())  # empty in, empty out
        cars = req.carrier_ids
        return Bundle(
            juris, basis,
            tuple(await q.fetch_statements(s, cars, juris, req.lob_code, req.class_label, on)),
            tuple(await q.fetch_sop_rules(s, cars)),
            tuple(await q.fetch_licences(s, juris)),
            tuple(await q.fetch_appointments(s, cars, juris)),
            tuple(await q.fetch_chunk_scopes(s, cars)),
        )  # fmt: skip
