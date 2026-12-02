# 0001 — Postgres with pgvector as both ledger and vector index

**Status:** accepted · **Date:** 2026-12-02

## Context

Underwriting content is prose that needs semantic recall and predicates that
need exact matching. Delta ingestion needs transactions, foreign keys and
atomic multi-row commits to be correct under partial failure.

## Decision

PostgreSQL 16 with `pgvector` holds the source registry, the chunk ledger, the
enrichment metadata and the embeddings in one transactional boundary. The
vector index is a rebuildable projection of the ledger, never a source of
truth.

## Consequences

- A failed ingestion run is recoverable rather than corrupting.
- An engine change is a rebuild in hours, not a migration in weeks.
- Past roughly 10–20M vectors, or when per-tenant index isolation becomes
  contractual, vectors move to Qdrant and the ledger stays here.
- `ts_rank` is not BM25. Acceptable for exact code and name matching; revisit
  `pg_search` or OpenSearch only after measuring that ranking is the problem.
