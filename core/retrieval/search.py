"""The entry point: embed the query, then search both scopes. No generative model anywhere in this
path (docs/06; PLAN Phase E). The embedder is a retrieval component, and so is the reranker later."""

from collections.abc import Sequence
from dataclasses import replace

from core.db.repositories.search import Probe
from core.db.repositories.vectors import vector_literal
from core.models.context import CallScope, TenantContext
from core.models.search import Hit, SearchRequest, SearchResult
from core.retrieval.scope import RetrievalDeps, search_scopes
from core.retrieval.scope_label import jurisdiction_match
from core.retrieval.timing import Timer


async def retrieve(
    deps: RetrievalDeps, ctx: TenantContext, req: SearchRequest, trace_id: str
) -> SearchResult:
    s = deps.settings
    timer = Timer()
    with timer.stage("embed"):
        (vec,) = await deps.gateway.llm_embed([req.query], CallScope(ctx.tenant_id, trace_id))
    probe = Probe(req.query, vector_literal(vec), req.filters, s.embedding_version, s.embed_dim)
    both = req.with_unstated and bool(req.filters.jurisdictions)
    if both and req.order == "topic":
        # ADR 0063: the state's matches and the guides naming none, ranked together by relevance. The
        # label on each chunk says which is which; none is read as a match it is not (invariant 2).
        probe = replace(probe, reach="union")
    result = await search_scopes(deps, ctx, probe, req.k, req.include_global)
    timings = {**timer.ms, **result.timings_ms}
    hits = _labelled(result.hits, req.filters.jurisdictions)
    if not both or req.order == "topic":
        return SearchResult(hits, timings)
    # ADR 0052: the same question over the chunks no jurisdiction filter can match, kept apart
    apart = await search_scopes(
        deps, ctx, replace(probe, reach="unstated"), req.k, req.include_global
    )
    timings |= {f"unstated_{k}": v for k, v in apart.timings_ms.items()}
    return SearchResult(hits, timings, _labelled(apart.hits, req.filters.jurisdictions))


def _labelled(hits: Sequence[Hit], asked: Sequence[str]) -> tuple[Hit, ...]:
    """ADR 0055: each hit says how it meets the asked states (core/retrieval/scope_label.py)."""
    return tuple(
        replace(h, jurisdiction_match=jurisdiction_match(
            h.jurisdiction_mode, h.jurisdictions, h.jurisdiction_exclusions, asked
        ))
        for h in hits
    )  # fmt: skip
