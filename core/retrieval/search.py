"""The entry point: embed the query, then search both scopes. No generative model anywhere in this
path (docs/06; PLAN Phase E). The embedder is a retrieval component, and so is the reranker later."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace

from core.db.repositories.search import Probe
from core.db.repositories.vectors import vector_literal
from core.models.context import CallScope, TenantContext
from core.models.search import Filters, Hit, SearchRequest, SearchResult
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
    # ADR 0083: the state's matches and the guides naming none, ranked together by relevance. The label
    # on each chunk says which is which; none is read as a match it is not (invariant 2). The unconfirmed
    # search (ADR 0059) keeps the plain probe.
    main = replace(probe, reach="union") if both and req.order == "topic" else probe

    async def unknown_state(filters: Filters | None) -> tuple[Hit, ...]:
        """Every candidate, not k: the caller leaves out text that does name a state, then cuts."""
        if filters is None:
            return ()
        with timer.stage("unconfirmed"):
            pool = 2 * s.retrieval_candidates  # both arms, when they agree on nothing
            blind = replace(probe, filters=filters)
            return (await search_scopes(deps, ctx, blind, pool, req.include_global)).hits

    result, unconfirmed = await asyncio.gather(
        search_scopes(deps, ctx, main, req.k, req.include_global), unknown_state(req.unconfirmed)
    )
    timings = {**timer.ms, **result.timings_ms}
    hits = _labelled(result.hits, req.filters.jurisdictions)
    if not both or req.order == "topic":
        return SearchResult(hits, timings, unconfirmed=unconfirmed)
    # ADR 0072: the same question over the chunks no jurisdiction filter can match, kept apart
    apart = await search_scopes(
        deps, ctx, replace(probe, reach="unstated"), req.k, req.include_global
    )
    timings |= {f"unstated_{k}": v for k, v in apart.timings_ms.items()}
    unstated = _labelled(apart.hits, req.filters.jurisdictions)
    return SearchResult(hits, timings, unconfirmed=unconfirmed, unstated=unstated)


def _labelled(hits: Sequence[Hit], asked: Sequence[str]) -> tuple[Hit, ...]:
    """ADR 0075: each hit says how it meets the asked states (core/retrieval/scope_label.py)."""
    return tuple(
        replace(h, jurisdiction_match=jurisdiction_match(
            h.jurisdiction_mode, h.jurisdictions, h.jurisdiction_exclusions, asked
        ))
        for h in hits
    )  # fmt: skip
