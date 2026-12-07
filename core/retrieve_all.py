"""One request, two answers from one tenant context: the chunks (retrieval) and the per-state decision
(assemble, then pure resolution). The caller resolved entities and names them; nothing here reads a state,
carrier or class out of the question (ADR 0010 G3). Not a route (20-line rule) and not resolution (no IO)."""

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date
from uuid import UUID

from core.assemble import AssembleRequest, assemble
from core.config.settings import Settings
from core.db import AsyncEngine, tenant_session
from core.db.repositories import resolution_inputs as q
from core.db.repositories.search import fetch_chunks
from core.models.context import TenantContext
from core.models.resolution import SopContext
from core.models.resolve import Resolution, Truncated
from core.models.search import Filters, Hit, SearchRequest, SearchResult
from core.resolve import resolve_all
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from core.retrieval.timing import Timer


class ClassCodesNotSupportedError(ValueError):
    """`class_codes` is reserved: no guide prints a code and no crosswalk is verified, so a filter on
    it would always answer empty, and empty reads as a gap (ADR 0029 item 2)."""


@dataclass(frozen=True)
class RetrieveRequest:
    query: str
    jurisdictions: tuple[str, ...] = ()
    carrier_ids: tuple[UUID, ...] = ()
    lob_codes: tuple[str, ...] = ()
    class_label: str | None = None
    class_codes: tuple[str, ...] = ()
    k: int = 8
    include_global: bool = True
    as_of: date | None = None

    def __post_init__(self) -> None:
        if self.class_codes:
            raise ClassCodesNotSupportedError("class_codes is reserved; send class_label")
        SearchRequest(self.query, Filters(self.jurisdictions), self.k)  # refuses a bad state or k


@dataclass(frozen=True)
class Resolved:
    resolution: Resolution
    jurisdictions: tuple[str, ...]
    jurisdiction_basis: str
    cache_token: str
    carriers: tuple[str, ...]
    timings_ms: dict[str, float]
    evidence: dict[str, Hit]  # statement id -> the chunk it came from


@dataclass(frozen=True)
class Retrieved:
    result: SearchResult
    resolved: Resolved


# VERIFY: an SOP edit moves the token only if it bumps the tenant epoch or changes the rule-id set (docs/verify.md).
def _token(epochs: dict[str, int], rule_ids: list[str]) -> str:
    """Opaque on purpose: a hash of the epochs this request read and its SOP rule set, never a counter
    (an agency must not watch GLOBAL's numbers to infer activity, docs/02)."""
    blob = json.dumps({"epochs": sorted(epochs.items()), "sop": sorted(rule_ids)})
    return hashlib.sha256(blob.encode()).hexdigest()


def _cited(res: Resolution) -> dict[str, str]:
    """Every statement a verdict shows (winner, tied, losers, context) and its source chunk: a verdict
    is cited whatever `include_global` did to the chunk list (invariant 11)."""
    out: dict[str, str] = {}
    for m in res.by_lob.values():
        for r in m.results:
            f = r.fact
            shown = [f.winner, *f.tied, *f.context, *(x.statement for x in f.losers)]
            out.update(
                {x.statement_id: x.source_chunk_id for x in shown if x and x.source_chunk_id}
            )
    return out


def _lob(req: RetrieveRequest) -> str | None:
    """One named line is fetched by name; none or several are fetched whole and resolved per line."""
    return req.lob_codes[0] if len(req.lob_codes) == 1 else None


async def resolve_request(
    engine: AsyncEngine, settings: Settings, ctx: TenantContext, req: RetrieveRequest
) -> Resolved:
    """Assemble and resolve, with no search: what GET /carriers/{id}/appetite returns on its own."""
    timer, on = Timer(), req.as_of or date.today()
    with timer.stage("assemble"):
        b = await assemble(
            engine, ctx,
            AssembleRequest(req.carrier_ids, req.jurisdictions, _lob(req), req.class_label,
                            req.as_of, settings.max_resolved_carriers),
        )  # fmt: skip
    with timer.stage("resolve"):
        ctx_sop = SopContext(on, settings.sop_stale_months)
        res = resolve_all(b, b.carriers, req.lob_codes, req.class_label, ctx_sop)
    if b.matched is not None and b.matched > len(b.carriers):
        res = Resolution(res.by_lob, res.skipped, Truncated(b.matched, len(b.carriers)))
    chunk_of = _cited(res)
    async with tenant_session(engine, ctx) as sess:
        epochs = await q.fetch_epochs(sess, ctx.tenant_id, b.carriers)
        chunks = await fetch_chunks(sess, [UUID(c) for c in set(chunk_of.values())])
    token = _token(epochs, [r.rule_id for r in b.sop_rules])
    evidence = {sid: chunks[UUID(c)] for sid, c in chunk_of.items() if UUID(c) in chunks}
    return Resolved(res, b.jurisdictions, b.basis, token, b.carriers, timer.ms, evidence)


async def retrieve_resolved(
    deps: RetrievalDeps, ctx: TenantContext, req: RetrieveRequest, trace_id: str
) -> Retrieved:
    r = await resolve_request(deps.engine, deps.settings, ctx, req)
    # "no state" is the licensed set, never all states: with none, nothing is searched either
    hits = SearchResult((), {})
    if r.jurisdictions:
        sr = SearchRequest(
            req.query, Filters(r.jurisdictions, req.carrier_ids), req.k, req.include_global
        )
        hits = await retrieve(deps, ctx, sr, trace_id)
    return Retrieved(hits, replace(r, timings_ms={**hits.timings_ms, **r.timings_ms}))
