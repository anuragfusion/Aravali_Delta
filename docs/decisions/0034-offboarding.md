# ADR 0034: tenant offboarding and onboarding (G2b)

Status: owner-approved 2026-12-07. Built, tests first. Owns `core/offboarding.py`,
`core/db/repositories/offboarding.py`, `POST /v1/tenants`, `DELETE /v1/tenants/{id}`.

## Decisions

1. **The `tenants` row goes LAST.** docs/13 listed it last among the Postgres tables but put object storage
   and KMS after the database. Stores outside Postgres cannot be atomic with it: if the row were deleted first
   and S3 then failed, nothing would mark the half-erased tenant. Order now: status `offboarding` (marker) ->
   cache -> gateway keys -> ALL Postgres tables in one transaction (docs/13 order, plus `tenant_models`) ->
   object storage -> KMS -> delete the row and write `tenant.offboarded`. Every step is idempotent, so a
   second `DELETE` finishes a failed one. A receipt per store is written to `audit_log` (no FK to tenants).
2. **`tenant_models` is in the erase list** (ADR 0011 required it; docs/13 had omitted it). A test derives
   the list from the catalogue, so a table with a `tenant_id` column that is not erased fails the build.
3. **The row is deleted; the id is never reused.** Keeping the row would keep the agency's name, which is
   the retention offboarding exists to end. `onboarding` refuses any id with a `tenant.offboarded` receipt
   in `audit_log` (409), so old receipts can never read as a new agency's. Status `offboarded` is unused.
4. **A tenant being offboarded is refused with 403**, not served partial data. The status is read in the
   statement that already sets the tenant context (`core/db/session.py`), so the hot path pays no extra
   round trip (a test counts the statements). A tenant with no row is still served GLOBAL only, as before.
   This also stops a tenant-ingest job for that tenant.
5. **`DELETE` takes `{"confirm_id": "<same id>"}`.** Named so as not to resemble a tenant field. The scan
   of invariant 18 (`TENANT_NAMES`) matches whole keys and applies to agency tokens only; a service token
   names the tenant in the path by design (ADR 0031).
6. **Service role only** (`get_service`): an agency token, and the `fbspl_reviewer` token, get 403. GLOBAL
   gets 403 whoever asks (`TenantProtectedError`); unknown tenant 404.
7. **No migration was needed**: `aravali_service` already holds DELETE on every table erased (a test asserts
   it from `has_table_privilege`, so a future table cannot lose it silently).

## Spend records: decided, not left open

Two different stores:
- **Aravali `llm_spend`** is erased at offboarding (docs/13 list). It carries tenant, task, model, tokens and
  cost, no content, but it is the agency's.
- **LiteLLM's own spend schema** (the `litellm` database) is NOT erased by this procedure. Decision: it is
  kept for **13 months** for billing reconciliation (one year plus one billing cycle), then purged. The number
  is a proposal and needs the owner's (and whoever owns retention policy's) confirmation. The purge job does
  not exist yet; it must exist **before the first real tenant is onboarded**. Until then the dev stack holds
  only fictitious tenants. Not "open": a decision with a reason, a number and a deadline.

## Onboarding makes a tenant that works (built after review)

`POST /v1/tenants` also provisions one gateway virtual key per task, BEFORE the tenant row, stores only the
hashes and returns the secrets once (201 body). If anything fails the keys are revoked and no tenant row
exists: a tenant that cannot call a model is never created.

## Release blockers (verify.md)

The KMS stand-in and the spend-retention period are settled together, before the first real tenant: until
then per-tenant encryption does not exist and three isolation layers are in force, not four.

## Not built

- A real KMS. `core/storage/kms.py` is a local stand-in that names and "revokes" a key; it protects
  nothing (verify.md).
