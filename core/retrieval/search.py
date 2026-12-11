"""The entry point: embed the query, then search both scopes. No generative model anywhere in this
path (docs/06; PLAN Phase E). The embedder is a retrieval component, and so is the reranker later."""

from dataclasses import replace

from core.db.repositories.search import Probe
from core.db.repositories.vectors import vector_literal
from core.models.context import CallScope, TenantContext
from core.models.search import SearchRequest, SearchResult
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
    result = await search_scopes(deps, ctx, probe, req.k, req.include_global)
    timings = {**timer.ms, **result.timings_ms}
    if not (req.with_unstated and req.filters.jurisdictions):
        return SearchResult(result.hits, timings)
    # ADR 0052: the same question over the chunks no jurisdiction filter can match, kept apart
    apart = await search_scopes(deps, ctx, replace(probe, unstated=True), req.k, req.include_global)
    timings |= {f"unstated_{k}": v for k, v in apart.timings_ms.items()}
    return SearchResult(result.hits, timings, apart.hits)
