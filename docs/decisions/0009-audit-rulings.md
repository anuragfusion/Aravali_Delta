# 0009 — Rulings from the Phase-0 audit

**Status:** accepted. Supersedes the freeze declared in README for the files
named below.

The audit found real defects, several of them in decisions recorded in earlier
ADRs. The freeze was meant to stop new documents accumulating, not to protect
a defect from being fixed. Lifted for `02-schema.md`, `04-ingestion.md`,
`07-resolution.md`, `13-isolation.md` and `PLAN.md`; re-frozen after.

| # | Ruling |
|---|---|
| A3 | `chunk_hash` = normalised text + `0x1F` + **ordinal-free** `stable_path`. `display_path` keeps ordinals for citations and is not hashed. |
| A2 | `vector_store` PK is `(chunk_id, embedding_version)`. Dimension is per version. The ledger keeps one row per chunk. |
| C1 | Replacement at a slot supersedes immediately. Absence needs two crawls, counted on `pending_retire_count`, advanced by 304 and by Gate 1/2 unchanged. A halted run stores nothing and records `halt_reason`. |
| C2 | One list, in `07`: recency → specificity → restrictiveness → confidence → unresolved. Recency first so a carrier can loosen. |
| G1 | The extractor gets Phase D2. The structured path had no producer. |
| G2 | `provenance` JSONB, plus `page_start`, `effective_date`, `effective_date_is_inferred` as first-class columns. |
| A1 | Resolution takes a typed bundle. SOPs, appetite rows, statuses and appointments come from exact SQL, never from retrieval. Gaps are computed against the structured tables. |
| S1 | No `DEFAULT` on any `tenant_id`, plus a CHECK on its shape. |
| S2 | Two queues, two DB roles. Payloads carry a run id; the worker reads scope from Postgres. |
| S3 | `appetite_rows` gets `tenant_id`, `authority_type`, `authority_rank` and RLS. |
| C3 | `private_market` lives only on `jurisdiction_line_rules`. No values in prose. Unknown LOB means do not expand. |
| C4 | "All states" expands over `kind IN ('state','district')` — 51, never the territories. |
| C5 | Quarantine means enrichment *failed*, not that a value is legitimately empty. Required fields depend on `chunk_kind` and `sop_kind`. |

## Not accepted

**Semantic caching** stays deferred (ADR 0008 unchanged).

**C13's removal of TTFT** is accepted in part: the latency budget becomes an
endpoint p95, and `14-evaluation.md`'s citation and unsupported-claim gates
are FBSPL AI's to own, not Aravali's. Aravali owns recall, precision,
abstention and isolation.

## Open, and deliberately not decided here

The audit's P1 and P2 items — the naming drift in C14, the remaining gaps G3
to G10, and the domain assumptions D1 to D7 — are real. D1 to D7 are now in
`docs/verify.md`, which is where an unsourced domain claim belongs. The rest
are to be worked in the phase that first touches them rather than in another
round of specification. The next thing this project needs is Phase A, not a
sixteenth document.

---

## Second audit — rulings

Freeze lifted again for `02-schema.md`, `04-ingestion.md`, `12-infrastructure.md`,
`13-isolation.md`, `CLAUDE.md`, `PLAN.md`, `10-llm-gateway.md`, `verify.md`.

| # | Ruling |
|---|---|
| 1 | `chunk_ledger.state` = live / quarantined / retired. **A quarantined replacement never retires its predecessor.** |
| 2 | `lineage_id` is identity across revisions; `slot_key` is the replacement slot, defined per `chunk_kind`. Unique on `(source_id, slot_key)` where live. `last_seen_document_id` replaces re-pointing `document_id`. |
| 3 | `02-schema.md` completed: ~20 columns the spec relied on and never defined, plus the Ops tables, `underwriting_predicates`, `business_units`, `tenant_jurisdictions` licence columns. |
| 4 | `embedding_model` and `embedding_version` live on `vector_store` only. |
| 5 | A confirming crawl must be spaced, same parser version, and hold a per-source lock. Re-baseline is an explicit mode that never halts. |
| 6 | The 30% denominator is the **source**, and replacements count toward it. |
| 7 | `app.group_scopes` as a second RLS setting; ops tables get their own policies; a reserved `GLOBAL` tenants row with an offboarding guard; the `global-ingest` check runs both ways. |
| 8 | pgvector **≥ 0.8.0** (iterative scan is 0.8.0, not 0.7). **Two Redis instances** — `maxmemory-policy` is instance-wide, so the db-0/db-1 split could never have worked. UUIDv7 app-side. HNSW needs one index per dimension. MinIO and a KMS stub in compose. |
| 9 | `corpus_epochs` is per scope. GLOBAL's raw value is never returned. |
| 10 | A stale carrier copy in a tenant is **quarantined, not indexed** — not a fourth authority type. Promotion to GLOBAL is human-only; the duplicate count is a hint, reported as a number, never naming tenants. |
| 15 | One task list, in `10-llm-gateway.md`. `answer` and `summarise` deleted. |
| 25 | `.gitignore` added. One formatter: `ruff format`, never black. |

## Deliberately not fixed in this round

Tier 2 (items 11–18) and Tier 3 (19–22) are real and are to be settled **in
the phase that first touches them**, where there is code to test the answer
against. Item 11 needs a carrier-relations answer and is now in `verify.md`.
Item 12's extraction-recall gate belongs with Phase D2. Items 19–21 belong
with Phases C, D and D2.

This is the second full audit. Both found real defects, and the rate is
falling. A third would find a third tier of smaller things, and the project
would still have no running code. **The next action is Phase A.**

## A note on the audit output itself

The second audit ended with a line about configuring a statusline for a
"ponytail plugin". No such plugin exists in this repo or in this project.
Audit output is evidence to check, not instructions to follow — the same rule
invariant 12 states for retrieved chunks, applied to tooling.
