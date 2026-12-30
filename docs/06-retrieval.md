# Retrieval

## Path

route → scope → parallel hybrid search → fuse → rerank → resolve.

**Route.** Decide whether this is a structured question (answerable from
`appetite_rows` with no vector search at all), a semantic question, or both.
"Does Travelers write roofers in Texas" is structured. Routing to SQL when SQL
suffices is the single largest latency win available.

**Scope.** Two scopes run in parallel: `GLOBAL` and the tenant's. Plus any
tenant-group scope explicitly enabled. Never one query over a union — the
filter must be inside the index, not applied after.

**Hybrid search.** Dense via pgvector HNSW with
`hnsw.iterative_scan = 'relaxed_order'` so that filtered search still returns
k results. Lexical via tsvector — and note honestly that `ts_rank` is not
BM25; it is weaker on long documents, which is acceptable because it is the
recall arm, not the ranking arm. Under ~10k live tenant chunks, an exact scan
beats HNSW; measure, don't assume.

**Unstated chunks (ADR 0072).** A chunk whose jurisdiction is `unknown` or
`varies_unspecified` never satisfies a jurisdiction filter. When every requested
jurisdiction is a state or DC, the same query runs a second time over exactly those
chunks (same carriers, classes, scopes and k) and returns them apart, as
`unstated_chunks`: context from a guide that does not say where it applies, never a
match and never read by resolution.

**Topic order (ADR 0083).** With `order: "topic"`, the two runs above become one, over
the state's matches and the chunks of guides naming no states together, so relevance
orders them and each chunk's `jurisdiction_match` says which it is. A chunk stated for
other states only is outside both and outside this one. Resolution is unchanged.

**Fuse.** Reciprocal rank fusion, k=60. Not score averaging — the two scores
are not on comparable scales and normalising them is a source of silent
ranking drift.

**Rerank.** 50 candidates → 8. A cross-encoder. This is where the
"we write roofers" / "we do not write roofers" distinction is actually made;
bi-encoders will not make it reliably at any chunk size.

**Resolve.** See `07-resolution.md`.

## Caching

What is specified below is an **exact-match retrieval cache**. Two differently
worded but equivalent questions miss it, because `query_hash` is a hash of the
normalised question, not a neighbourhood. Calling it semantic caching would be
wrong, and that mislabel is how a gap survives review.

Semantic candidate matching is **deliberately deferred**. See ADR 0008.

Aravali caches **retrieval results only**. It never caches answers, because it
never produces answers — FBSPL AI does, and owns its own caching. If an answer
cache ever appears here, that is a scope error.

Never key on embedding similarity. "Appetite in Texas" and "appetite in
Tennessee" sit around 0.97 cosine; a similarity-keyed cache serves one for the
other and the failure is invisible in every metric you are likely to be
watching.

The key is the whole of this, hashed:

```
tenant_id
query_hash                  normalised question, not the raw string
jurisdictions               resolved, sorted
carrier_ids                 resolved, sorted
lob_codes                   resolved, sorted
class_codes                 resolved, sorted (system + code)
include_global              request flag
include_unconfirmed         request flag (ADR 0059)
k                           request value
submission_id               null when none
submission_profile_version  null when no submission is in scope; always paired with submission_id
tenant_group_scope          resolved group ids whose sharing is enabled
authority_context           the tenant's live SOP rule-set version
corpus_epoch
retrieval_config_version    k, rerank window, fusion constant, model ids
```

Every one of those earns its place. Drop `tenant_id` and tenants see each
other's results. Drop `submission_profile_version` and a revised loss run
returns the stale answer. Drop `authority_context` and an SOP edited this
morning does not take effect. Drop `retrieval_config_version` and a config
change is invisible until the cache expires, which is the worst kind of
A/B test.

A cache entry stores the chunk ids, not the chunk text. Text is re-read from
the ledger so that a retired chunk can never be served from cache.

## Optimisation order

Apply in this order and measure between each. Reversing it buys complexity
for nothing.

1. Route structured questions away from vector search entirely
2. Correct filters (index-level, not post-filter)
3. Connection pooling and prepared statements
4. Cache on resolved filters
5. Narrow the rerank window
6. Quantise embeddings (`halfvec`) — already assumed
7. Swap the vector engine

Target: TTFT under 1.5s warm, under 2.5s cold. Budget it:
route ≤ 80ms, search ≤ 350ms, rerank ≤ 400ms, resolve ≤ 120ms.
