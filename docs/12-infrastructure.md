# Infrastructure specification

Build these in Phase A. They are specified here rather than pre-written so
that versions and layout are decided against what actually gets installed.

## Services (local compose)

| Service | Notes |
|---|---|
| `postgres` | 16 with pgvector **≥ 0.8.0** — `halfvec` arrived in 0.7.0 but iterative scan in 0.8.0, and `SET hnsw.iterative_scan` fails on 0.7.x. Healthcheck must pass before the API starts |
| `redis-queue` | arq queue. `noeviction` |
| `redis-cache` | retrieval cache. `allkeys-lru` |
| `litellm` | LiteLLM Proxy, its own config file, its own Postgres schema for spend |
| `api` | FastAPI, uvicorn, hot reload in dev |
| `worker-tenant`, `worker-global` | arq workers, same image as `api`, different command. One per queue (`tenant-ingest` / `global-ingest`), each with its own DB role and credentials (`13-isolation.md`) |
| `otel-collector` | Optional locally, required in staging |

The API image and the worker image are the same image. Two images is two
dependency sets that drift.

## Redis

**Two instances, not two logical databases.** `maxmemory-policy` is an
instance-wide setting; it cannot be `noeviction` on db 0 and `allkeys-lru` on
db 1 of the same server. An earlier version of this document said it could,
and the Phase A test that was supposed to assert it could never have passed.

| Instance | Use | Eviction | If it is down |
|---|---|---|---|
| `redis-queue` | arq queue | `noeviction` | Ingestion stops. Correct |
| `redis-cache` | retrieval cache | `allkeys-lru` | Queries run uncached. Correct |

Separate instances, separate clients, separate pools. On one instance with a
shared LRU policy, cache pressure evicts queued jobs and ingestion work
disappears silently.

**Key namespace.** `arv:{env}:{purpose}:{tenant_id}:{hash}`. The tenant id is
in the key itself, not only in the hashed payload, so that a tenant's cache
can be dropped with a scan and so that a key collision across tenants is
impossible by construction rather than by trusting the hash.

**TTL.** Cache entries get a TTL as a backstop only — correctness comes from
`corpus_epoch` and `authority_context` in the key, not from expiry. Start at
one hour and treat a change to it as a tuning decision, never as a fix for a
staleness bug. If stale data appears, the key is wrong.

**The cache is never authoritative.** It stores chunk ids, not chunk text
(see `06-retrieval.md`). A miss, a corrupt value or a connection failure must
fall through to Postgres, never raise to the caller. `GET` failures are logged
at WARN and the request continues. `SET` failures are logged at DEBUG and
ignored.

**Not in Redis:** sessions, tenant context, rate-limit state that affects
isolation, or anything whose loss would change an answer rather than its
latency.

LiteLLM's own Redis usage, if enabled, points at `redis-cache` and is its
concern, not the application's.

## Things that need a dependency or a decision, not an assumption

- **UUIDv7.** Postgres 16 has no native `uuidv7()`. Generate app-side and name
  the library in `pyproject`; do not write a DEFAULT that does not exist.
- **Phase A benchmark spike (ADR 0010 A1).** Before committing to per-tenant
  partial HNSW indexes, measure on a realistic synthetic corpus: (a) does the
  planner pick a partial index when the tenant id arrives as a bound parameter,
  in a prepared/generic plan, and under an RLS qual on `current_setting()`;
  (b) does a selective jurisdiction/class filter still return `k` under
  `hnsw.iterative_scan` and `hnsw.max_scan_tuples`; (c) exact scan versus HNSW
  below the ~10k threshold. The result is an ADR, not a guess. Index DDL runs as
  the migration/owner role, never the app role.
- **Object storage and KMS** live in `core/storage/`, the one `core/` package
  allowed to import boto3 (explicit import-linter exception). Nothing else in
  `core/` names a cloud SDK.
- **HNSW dimension.** An HNSW index is built on a fixed dimension, so
  "dimension per `embedding_version`" means one partial index per version with
  a cast, not one index over a mixed column. Plan the cutover accordingly.
- **Object storage and KMS** have no stand-in in compose, yet `13-isolation.md`
  requires both. Add MinIO and a local KMS stub in Phase A, or the isolation
  tests cannot run locally.
- **Playwright** is in the Dockerfile but PLAN defers the crawler. Keep the
  stage (it is cached and costs nothing) and say so, or drop it until Phase C.
- The stack is **arq**. Any mention of Celery in this repo is a leftover and
  is wrong.

## Dockerfile

Multi-stage. Builder installs with uv into a venv; runtime copies the venv
only. Non-root user. No build toolchain in the final layer. Playwright's
browser download is its own stage so that an application code change does not
re-download Chromium.

## pyproject

Python 3.12. uv for resolution. Pinned, with a lockfile committed.
Dependency groups: `core`, `api`, `worker`, `dev`.
`core` must not depend on FastAPI, arq or boto3 — enforce this with an import
linter rule in CI, not by convention.

Tooling: ruff for both lint and format — black is not used anywhere in this
repo; mypy strict on `core/`, pytest with
`--cov-fail-under`, alembic for migrations.

## Environments

Local → staging → production. Staging runs against a copy of the GLOBAL
corpus and synthetic tenants only; never a copy of real tenant data. Per-tenant
KMS keys mean a production restore into staging is not merely inadvisable but
technically awkward, which is the point.

## Secrets

Never in the repo, never in the image, never in a log. `.env` is in
`.gitignore` and in the Claude deny list.

## Dev stack gotchas (found on the first real-data run, 2026-12-07)

- **`make seed` is not part of `make dev`.** A migrated, unseeded database has empty `jurisdictions` and
  `lines_of_business`, and the first real ingest dies on a foreign key (`appetite_rows_lob_code_fkey`).
  No unit or integration test sees this: they insert their own `TEST_LOB`. `/readyz` now answers 503 and
  names the empty reference tables.
- **`EMBEDDING_MODEL` is empty in `.env` on purpose** (ADR 0022: a worker refuses to start unless the
  settings name the model the gateway runs). The gateway runs `ollama/bge-m3`. Set it for the worker and
  for any script, for example `EMBEDDING_MODEL=ollama/bge-m3 docker compose -f ops/compose.yml --env-file
  .env up -d worker-global` and `EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.real_retrieve ...`.
- **`CACHE_TOKEN_SECRET`** must be set for `/v1/retrieve` (it keys the cache token); `JWT_ISSUER` and
  `JWKS_URL` for any authenticated route (ADR 0031).
- **`worker-global` is a separate container** and is not started by default in every setup. Queued jobs
  expire in Redis if no worker runs: 26 sources were seeded and left `pending` for three days with nothing
  alerting. A run still `pending` after its job expired is re-enqueued by hand
  (`arq` `enqueue_job("ingest_job", run_id, _queue_name="global")`); there is no alert for this yet.
- **Real-data smoke test:** `uv run python -m ops.real_retrieve "..." --carrier CNA --class-label "..."
  --state US-TX` runs embed, search, assemble and resolve against the dev DB. `ops.seed_corpus FILE ...`
  ingests only the named manifest files.
