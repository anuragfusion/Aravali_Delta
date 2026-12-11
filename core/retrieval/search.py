"""The entry point: embed the query, then search both scopes. No generative model anywhere in this
path (docs/06; PLAN Phase E). The embedder is a retrieval component, and so is the reranker later."""

import asyncio
from dataclasses import replace

from core.db.repositories.search import Probe
from core.db.repositories.vectors import vector_literal
from core.models.context import CallScope, TenantContext
from core.models.search import Filters, Hit, SearchRequest, SearchResult
from core.retrieval.scope import RetrievalDeps, search_scopes
from core.retrieval.timing import Timer


async def retrieve(
    deps: RetrievalDeps, ctx: TenantContext, req: SearchRequest, trace_id: str
) -> SearchResult:
    s = deps.settings
    timer = Timer()
    with timer.stage("embed"):
        (vec,) = await deps.gateway.llm_embed([req.query], CallScope(ctx.tenant_id, trace_id))
    probe = Probe(req.query, vector_literal(vec), req.filters, s.embedding_version, s.embed_dim)

    async def unknown_state(filters: Filters | None) -> tuple[Hit, ...]:
        """Every candidate, not k: the caller leaves out text that does name a state, then cuts."""
        if filters is None:
            return ()
        with timer.stage("unconfirmed"):
            pool = 2 * s.retrieval_candidates  # both arms, when they agree on nothing
            blind = replace(probe, filters=filters)
            return (await search_scopes(deps, ctx, blind, pool, req.include_global)).hits

    result, unconfirmed = await asyncio.gather(
        search_scopes(deps, ctx, probe, req.k, req.include_global), unknown_state(req.unconfirmed)
    )
    timings = {**timer.ms, **result.timings_ms}
    if not (req.with_unstated and req.filters.jurisdictions):
        return SearchResult(result.hits, timings, unconfirmed=unconfirmed)
    # ADR 0052: the same question over the chunks no jurisdiction filter can match, kept apart
    apart = await search_scopes(deps, ctx, replace(probe, unstated=True), req.k, req.include_global)
    timings |= {f"unstated_{k}": v for k, v in apart.timings_ms.items()}
    return SearchResult(result.hits, timings, unconfirmed=unconfirmed, unstated=apart.hits)
