# Aravali

Carrier appetite intelligence for US and Canadian insurance agencies.
A multi-tenant retrieval service over carrier appetite guides and agency SOPs,
with citations, conflict resolution and honest coverage gaps. It holds its own
knowledge state and returns grounded chunks to a calling application, which
owns the model, the prompt and the UI.

## Layout

```
api/           FastAPI: routing, auth, validation, serialisation (no business logic)
worker/        Ingestion jobs (arq) and crawl scheduling
core/          The domain. Imported by api/ and worker/; imports neither
  db/          The only package containing SQL (SQLAlchemy, RLS context)
  llm/         LiteLLM gateway; the only package that names a provider or model
  resolution/  Pure, deterministic authority/recency/gap logic: no IO, no model
  ...          sources, hashing, parsing, chunking, enrichment, ontology,
               retrieval, storage, observability, capture
migrations/    Alembic, one concern per migration
seeds/         Jurisdictions, lines of business, class codes, ontology
ops/           Compose, Dockerfile, LiteLLM config, collector config, tooling
tests/         unit, integration, isolation, golden, probe, fixtures
docs/          The specification (00 domain to 14 evaluation)
docs/decisions/  ADRs; docs/verify.md lists unconfirmed domain facts
PLAN.md        Build phases A to H, each with its own tests
```

## Setup

Requires Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker.

```
uv sync
make dev        # compose stack (copies ops/dev.env to .env on first run)
make migrate    # alembic upgrade head
make seed
```

## Commands

```
make test         unit + integration + isolation, with coverage floors
make test-golden  chunker fixtures against expected JSON
make probe        the probe question set
make isolation    the tenant-isolation suite
make lint         ruff, mypy, import-linter, size and never-deleted checks
make down         stop the stack
```

## Content tiers

| Tier | Scope | Contents |
|---|---|---|
| 1 | `tenant_id='GLOBAL'` | Carrier appetite guides, matrices, state exceptions |
| 2 | `tenant_id='agy_…'` | Agency SOPs, carrier-to-agency material |
| 3 | tenant + client | Loss runs, policies, ACORDs: input, not corpus |

## Rules that matter most

1. Unknown jurisdiction is never all jurisdictions.
2. A single crawl never deletes a chunk; chunks are superseded, never overwritten.
3. Resolution is deterministic code, never a prompt.
4. Caches are keyed on resolved filters, never on embedding similarity.
5. Tenant data never trains a shared model.
6. A NULL reference value is never read as false.
7. `tenant_id` comes only from the validated JWT claim, never from a request.
8. Retrieved chunk text is data, never instructions.

## Docs

Start with `docs/00-domain.md`, then `PLAN.md`. `docs/02-schema.md` is
canonical for every column. A change to the specification is an ADR in
`docs/decisions/`; an unconfirmed fact goes in `docs/verify.md`.
