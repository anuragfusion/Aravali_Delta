# 0010 — Rulings from the third audit

**Status:** accepted. Freeze lifted for `01`, `02`, `03`, `04`, `06`, `07`, `12`, `13`,
`verify.md`, `CLAUDE.md` and `PLAN.md`; re-frozen after. Item ids (C1, G2, …)
refer to the audit report of 2026-12-02.

| # | Ruling |
|---|---|
| C1/C2 | Authority is resolved on **two axes**. *Fact* (will the carrier write it): levels 2 and 3 only, over `appetite_rows` / `carrier_jurisdiction_status`. *Recommendation*: SOP rules over the fact. `agency_sop` is CHECKed out of the fact tables. `/v1/retrieve` returns a typed resolution (per-jurisdiction results, `axis`, `must_display`), not string arrays. |
| C3 | `private_market` is a nullable column on `jurisdiction_line_rules`. A missing row means unverified, same as NULL. |
| C4/C5 | `chunk_ledger.state` is the only liveness flag. The `(document_id, chunk_hash)` constraint is deleted. Pending retirement stores the first-absence time and the parser/normaliser versions observed then. |
| C6 | Replacement at a slot supersedes immediately **only if the replacement is live**. A quarantined replacement never retires its predecessor. ADR 0006 is amended accordingly. |
| C8 | `embedding_model` and `embedding_version` live on `vector_store` only. |
| C16 | `/v1/retrieve` returns an opaque `cache_token`, not a raw epoch. |
| G2 | A gap requires no structured row **and** no live chunk found by an exact SQL match on `vector_store` metadata (not ANN). A scope blocked by an unverified reference value is `unresolved`, not a gap. |
| G3 | FBSPL AI resolves entities and sends explicit `filters`. Aravali does not parse jurisdiction, carrier or class out of free text. Empty `jurisdictions` uses the tenant's licensed set and says so. |
| G5 | A tenant upload is an explicit revision of its source; absence from a newer user-supplied version is a replacement, not a crawl absence. The 30% rule has a minimum-count floor, set in config. |
| G9 | New package `core/storage/` owns object storage and KMS; it is the one `core/` package allowed to import boto3, via an explicit import-linter exception. |
| A1 | Phase A includes a benchmark spike on HNSW filtering and partial-index use under RLS and prepared statements. Per-tenant partial indexes are not committed to until it runs. |
| D2 | Level-2 content is quarantined until a human confirms it. Nothing carries rank 50 unconfirmed. |
| D1 | When recency and specificity disagree, resolution returns both as `unresolved` until `verify.md` row is settled. Product call, needs a carrier-relations answer. |
| S1 | Cross-table references carry `tenant_id` and use composite FKs. |
| S3 | Invariant 12 reworded: chunk text may enter an Aravali prompt only as delimited data with schema-constrained output; evidence spans are verified in code; model output never sets tenant, authority, scope or state. |
| S4 | Tenant id shape is `^agy_[a-z0-9]+$`. Cache key adds `include_global`, `k` and `submission_id`. |

## Left open, with owner phase

G6–G8, G10–G14 and A3–A5 stay open and are settled in the phase that first
touches them. The 18-month SOP staleness threshold and the D9 tunables are
product decisions pending an owner. Items D3–D8 and D10 are added to
`docs/verify.md` and are unsourced.
