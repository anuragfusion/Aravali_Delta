"""One request, two answers from one tenant context: the chunks (retrieval) and the per-state decision
(assemble, then pure resolution). The caller resolved entities and names them; nothing here reads a state,
carrier or class out of the question (ADR 0010 G3). Not a route (20-line rule) and not resolution (no IO)."""

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from core.assemble import AssembleRequest, assemble
from core.db import tenant_session
from core.db.repositories import resolution_inputs as q
from core.models.context import TenantContext
from core.models.resolution import SopContext
from core.models.resolve import Resolution, Truncated
from core.models.search import Filters, SearchRequest, SearchResult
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
class Retrieved:
    result: SearchResult
    resolution: Resolution
    jurisdiction_basis: str
    cache_token: str
    timings_ms: dict[str, float]


def _token(epochs: dict[str, int], rule_ids: list[str]) -> str:
    """Opaque on purpose: a hash of the epochs this request read and its SOP rule set, never a counter
    (an agency must not watch GLOBAL's numbers to infer activity, docs/02)."""
    blob = json.dumps({"epochs": sorted(epochs.items()), "sop": sorted(rule_ids)})
    return hashlib.sha256(blob.encode()).hexdigest()


async def retrieve_resolved(
    deps: RetrievalDeps, ctx: TenantContext, req: RetrieveRequest, trace_id: str
) -> Retrieved:
    s, timer = deps.settings, Timer()
    with timer.stage("assemble"):
        bundle = await assemble(
            deps.engine, ctx,
            AssembleRequest(
                req.carrier_ids, req.jurisdictions, (req.lob_codes or (None,))[0]
                if len(req.lob_codes) <= 1 else None, req.class_label, req.as_of, s.max_resolved_carriers,
            ),
        )  # fmt: skip
    # "no state" is the licensed set, never all states: with none, nothing is searched either
    hits = SearchResult((), {})
    if bundle.jurisdictions:
        sr = SearchRequest(
            req.query, Filters(bundle.jurisdictions, req.carrier_ids), req.k, req.include_global
        )
        hits = await retrieve(deps, ctx, sr, trace_id)
    with timer.stage("resolve"):
        on = req.as_of or date.today()
        res = resolve_all(
            bundle,
            bundle.carriers,
            req.lob_codes,
            req.class_label,
            SopContext(on, s.sop_stale_months),
        )
    if bundle.matched is not None and bundle.matched > len(bundle.carriers):
        res = Resolution(res.by_lob, res.skipped, Truncated(bundle.matched, len(bundle.carriers)))
    async with tenant_session(deps.engine, ctx) as sess:
        epochs = await q.fetch_epochs(sess, ctx.tenant_id, bundle.carriers)
    token = _token(epochs, [r.rule_id for r in bundle.sop_rules])
    return Retrieved(hits, res, bundle.basis, token, {**hits.timings_ms, **timer.ms})
