# 0023. Retrieval, step E1: search over chunks

## Decision
`core/retrieval/` searches the chunk vectors: filters, dense and lexical arms, reciprocal rank fusion,
GLOBAL and the tenant's scope in parallel, per-stage latency. No generative model is reachable from it
(a test greps the package for the gateway's other calls); the embedder is the only model it calls.

- **Filters sit inside the query** (`core/db/repositories/search.py`), never applied to the top-k
  afterwards. A jurisdiction filter excludes `unknown` and `varies_unspecified` chunks by mode as well
  as by their empty array, so a chunk that names no jurisdiction can never satisfy one (invariants 2, 17).
  Callers pass RESOLVED codes (`US-TX`, `NAICS:238160`); anything else is refused, not guessed.
- **Two scopes, two queries, two transactions.** Never one query over a union (docs/06). Row-level
  security is the boundary underneath. Scores come from the same formula in both scopes, so they merge by
  score; ties go to the higher authority rank, then the id (a reproducible order). Authority is decided
  in Phase F, not here.
- **RRF k=60 over ranks only**, so no score from either arm can dominate. The lexical arm is
  `websearch_to_tsquery('english')` with `ts_rank_cd`: not BM25, and it only has to find candidates.
  (Amended by ADR 0078, 2026-12-14: it now searches the question's informative words.)
- **Text and liveness are re-read from the ledger**, so a retired chunk is never served from a cached id.
  Each hit carries source, page and the document version it was last seen in (invariant 11).
- `CallScope` moved to `core/models/context.py` so retrieval can name it without importing the HTTP
  client (an import contract caught this).

## What the HNSW test found
With a selective filter the planner can choose an exact bitmap scan plus sort instead of the HNSW index.
That is correct and returns k; `relaxed_order` iterative scan only matters when the index IS chosen. The
test forces the index path (as `docs/12` spike b asks), proves with a control that the same query WITHOUT
iterative scan returns fewer than k, and shows our query returns k. It builds a partial index per
embedding version with a cast, as the owner. **No HNSW index is created in production yet**: until the
spike is measured on a realistic corpus, the exact path is used, which is also what the planner picks
below the 10,000-chunk threshold. The DDL, per version and run as the owner, is the one in the test.

## Decisions by the owner
- E1 is done when the five mechanical tests pass. **recall@5 >= 0.90 belongs to E2**: it cannot be
  reached now and lowering the gate to make it reachable would make it meaningless.
- No reranker work until E2. When it comes: verify the image can be pulled, with its licence, BEFORE
  choosing it (the MinIO lesson), and do not assume Ollama serves rerankers (TEI or Infinity). Tenant
  text is never sent to a hosted reranker.
- No `country` column: Canada is out of scope and every row is US. Add it with the first Canadian
  carrier. **No line-of-business filter** until a mapping exists (Phase D2): it would never match.
- `invariant-auditor` stays on opus until the Phase E gate passes.

## The corpus is the limit, not the code
1,187 of 1,193 chunks from the five general guides have unknown jurisdiction, because those guides keep
state lists in notes that enrichment deliberately does not apply. Phase D2 extracts rows from tables
and meets the same wall where a table has no state columns. State-level questions need state-specific
documents (Hartford publishes about 21 state appetite PDFs whose titles name the states). They are
needed in the corpus before a state-filtered recall number means anything.

## The probe set (not written)
About 25 questions drafted from the real guides, each with its page and row for the owner to check,
including EXPLICIT NEGATIVES (a state not covered, a class never mentioned; the right answer is "not
established"). The held-back half is written by the owner from questions producers actually ask, some
with no answer in the corpus, and is never shown to the builder.
