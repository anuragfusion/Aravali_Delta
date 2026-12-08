"""Builds resolution's input bundle (docs/07 "Assembling the bundle"). Exact-key, batched queries in
one tenant session: it is neither a route (20-line rule) nor resolution (no IO). Nothing here comes
from retrieval, and nothing is filled in: a state the tenant is not licensed in is simply absent."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from core.db import AsyncEngine, AsyncSession, tenant_session
from core.db.repositories import resolution_inputs as q
from core.db.repositories.reference import fetch_reference
from core.models.context import TenantContext
from core.models.resolution import Bundle
from core.resolution.multistate import choose_jurisdictions


@dataclass(frozen=True)
class AssembleRequest:
    carrier_ids: tuple[UUID, ...]  # empty: the carriers with rows for the class, cut at `cap`
    jurisdictions: tuple[str, ...]  # empty: the tenant's licensed set, and the bundle says so
    lob_code: str | None  # None: every line, resolved one by one
    class_label: str | None
    as_of: date | None = None
    cap: int | None = None  # settings.max_resolved_carriers; needed when carriers are discovered


# VERIFY: `paper` is not assembled: no producer fills carrier_jurisdiction_status.admitted, so placement
# reports `unknown`, never `admitted` (docs/verify.md).
async def assemble(engine: AsyncEngine, ctx: TenantContext, req: AssembleRequest) -> Bundle:
    on = req.as_of or date.today()
    async with tenant_session(engine, ctx) as s:
        await q.require_request_role(s)
        juris, basis = choose_jurisdictions(
            req.jurisdictions, await q.fetch_licensed_jurisdictions(s, on)
        )
        cars, matched = req.carrier_ids, None
        if not cars and req.class_label and juris:
            if req.cap is None:
                raise ValueError("a cap is needed to discover carriers")
            cars, matched = await _discover(s, req, juris, on)
        if not juris or not cars:
            return Bundle(juris, basis, (), (), (), (), (), tuple(map(str, cars)), matched)
        ref = await fetch_reference(s)
        return Bundle(
            juris, basis,
            tuple(await q.fetch_statements(s, cars, juris, req.lob_code, req.class_label, on)),
            tuple(await q.fetch_sop_rules(s, cars)),
            tuple(await q.fetch_licences(s, juris)),
            tuple(await q.fetch_appointments(s, cars, juris)),
            tuple(await q.fetch_chunk_scopes(s, cars)),
            tuple(map(str, cars)), matched,
            frozenset(ref.universe("US") + ref.universe("CA")),  # "all states": never a territory
        )  # fmt: skip


async def _discover(
    s: AsyncSession, req: AssembleRequest, juris: tuple[str, ...], on: date
) -> tuple[tuple[UUID, ...], int]:
    got, matched = await q.fetch_carriers_for_class(
        s, str(req.class_label), juris, on, int(req.cap or 0)
    )
    return tuple(got), matched
