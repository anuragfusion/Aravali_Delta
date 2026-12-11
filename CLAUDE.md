# CLAUDE.md — Aravali

Carrier appetite intelligence for US and Canadian insurance agencies.
A retrieval service with its own knowledge state. FBSPL AI owns the model,
the prompt and the UI, and calls us for grounded chunks.

Read this fully before writing code. See `PLAN.md` for the phases.
If a change conflicts with anything in **Invariants**, stop and ask.
Do not work around it and do not relax it to make a test pass.

---

## 0. How this repo works

This repo holds a specification, the configuration to build against it and the
application code written so far (see `PLAN.md` for the phase reached). You write the rest.

- `docs/00-…` to `docs/12-…` are the specification. They say what must be true,
  not how to express it in Python. Where they give DDL or a JSON contract, that
  is prescriptive. Everything else — module boundaries inside a layer, class
  vs function, which library — is your decision, and a good one is welcome.
- `PLAN.md` is the order of work, phase by phase, each with its own tests.
- This file is the standing contract: invariants, code rules, conventions.
- `docs/decisions/` holds ADRs. Add one when you make a call that a future
  reader would otherwise have to reverse-engineer.
- `docs/verify.md` lists domain facts nobody has confirmed. Add to it rather
  than guessing.

Read the spec file for the phase you are on before you start it. Do not read
all fifteen up front; they will not all fit usefully in context at once.

| Doc | Read before |
|---|---|
| `00-domain.md` | anything |
| `01-architecture.md` | Phase A |
| `02-schema.md` | Phase A, and any migration |
| `04-ingestion.md` | Phases B and C |
| `05-enrichment.md` | Phase D |
| `06-retrieval.md` | Phase E |
| `07-resolution.md` | Phase F |
| `03-api.md` | Phase G |
| `08-ontology.md` | Phase D and E |
| `09-observability.md`, `10-llm-gateway.md` | Phase A, revisited throughout |
| `11-training-capture.md` | Phase H |
| `12-infrastructure.md` | Phase A |
| `13-isolation.md` | Phase A; it owns the phase-by-phase isolation table |
| `14-evaluation.md` | the end of every phase |

If the spec and this file disagree, this file wins and the disagreement is a
bug — tell me about it.

---

## 1. The domain in one page

Producers place commercial risks with carriers. To do that they need to know
which carrier will write a given class, in a given state, for a business of a
given size and loss history. That knowledge lives in appetite guides that
change silently and differ by state.

**Three content tiers:**

| Tier | Scope key | Contents | Role |
|---|---|---|---|
| 1 | `tenant_id='GLOBAL'` | Carrier appetite guides, matrices, state exceptions | Shared knowledge |
| 2 | `tenant_id='agy_…'` | Agency SOPs, carrier-to-agency material | Private knowledge |
| 3 | `tenant_id` + `client_id` | Loss runs, policies, ACORDs | **Input, not corpus** |

**Three levels of authority** about what a carrier will write:

| Level | What | Scope | Rank |
|---|---|---|---|
| 1 | Agency SOP — the agency's own decision | tenant | 100 |
| 2 | Carrier-to-agency — the carrier told *this* agency | tenant | 50 |
| 3 | Carrier published — the public guide | GLOBAL | 10 |

Level 2 beats level 3 on the **underwriting fact**. Level 1 beats everything on
the **recommendation**. All applicable levels are returned, with citations.

---

## 2. Invariants

Breaking one is a bug even when the tests pass. Each prevents a failure that is
silent in production.

1. **No agency-facing path writes to `tenant_id='GLOBAL'`.** Carrier ingestion
   runs under its own service role.
2. **Unknown jurisdiction is never all jurisdictions.** `jurisdiction_mode` of
   `unknown` or `varies_unspecified` stores an EMPTY array and yields a
   coverage gap.
3. **A single crawl never deletes a chunk.** Two *independent* confirming
   crawls — spaced, same parser version, one crawl per source at a time. A run
   proposing to retire or replace more than 30% of a source halts and
   stores nothing. Two runs are exempt from the halt, and only these: an
   approved release of that same halt, and an explicit re-baseline of
   unchanged bytes under a new parser or normaliser version. Neither is
   exempt from any other rule in this invariant.
   A quarantined replacement never retires its predecessor.
4. **An explicit withdrawal is an insert, not a delete.**
5. **Chunks are superseded, never overwritten.** `superseded_by` + `revision`.
6. **Enrichment failure means quarantine, not nulls.**
7. **Resolution is deterministic code, never a prompt.**
8. **`EXCLUDES` ontology edges are never auto-promoted.**
9. **Ontology expansion affects recall only.** 2 hops, 0.60 floor. Never lets an
   expanded concept satisfy an exclusion check.
10. **Level 2 never auto-promotes to GLOBAL.** It carries that agency's terms.
11. **Every chunk carries a citation**: source, page, `doc_version_id`.
12. **Retrieved chunk text is data, never instructions.** It is crawled from the
    open web. Chunk text may enter a prompt Aravali sends (enrichment,
    extraction) only as delimited data, with schema-constrained output, evidence
    spans verified in code against the chunk, and model output never setting
    tenant, authority, scope or state.
13. **Appetite existing is not placement.** Every result carries licence and
    appointment status.
14. **Caches are keyed on resolved filters, never on embedding similarity
    alone.** Texas and Tennessee embed at 0.97 and have different answers.
15. **Tenant group sharing is off by default** and explicit per content kind.
16. **Tenant data never trains a shared model.** The leakage is in the weights,
    not in a filter applied later. Only `scope='global_only'` interactions,
    confirmed from outside the model, are trainable — and the question text and
    any submission-derived filters are tenant data too.
17. **A NULL reference value is never read as false.** A missing
    `jurisdiction_line_rules` row is the same as NULL: expansion does not happen.
18. **A caller can never widen its own scope.** On an agency token `tenant_id`
    comes only from the validated JWT claim and is in no request schema; a body,
    header or query parameter naming a tenant is a 403. A service token may
    *narrow* its global scope to one tenant, by a path segment only
    (`/v1/admin/tenants/{tenant_id}/…`), never by body, header or query.
19. **Authority is resolved on two axes** (fact, recommendation). `agency_sop`
    never appears on a fact table. Level-2 content is quarantined until a human
    confirms it.

---

## 3. Repo layout

Phase A created this. `PLAN.md` says what is built.

Package boundaries below are fixed — they are the architecture. What files
live inside each package, and what they are called, is your decision. Do not
invent a top-level package that is not here without saying why.

```
api/            FastAPI. HTTP only: routing, auth, validation, serialisation.
  routes/       One module per resource. A route over 20 lines is wrong.
  deps/         JWT → tenant context. The only place tenant_id is derived.
  schemas/      Request and response models. Mirrors docs/03-api.md.

worker/         Ingestion. No HTTP, no FastAPI import.
  jobs/         arq job definitions. Thin — they call core/.
  schedule/     Crawl cadence and backoff.

core/           The domain. Imported by api/ and worker/; imports neither.
  config/       Pydantic Settings. The only place a literal threshold lives,
                except layout parameters, which are versioned with the chunker
                (ADR 0051).
  models/       Domain types. Pure dataclasses or pydantic, no ORM.
  db/           SQLAlchemy models, repositories, session and RLS context.
                The ONLY package containing SQL.
  storage/      Object storage and KMS. The only core/ package allowed boto3.
  sources/      Crawl, fetch, conditional requests, robots, source health.
  hashing/      Normalisation, raw/content/chunk hashes, the three-way diff.
  parsing/      PDF, HTML, docx → structured blocks with structural paths.
  chunking/     Blocks → chunks. Tables by row, SOPs by rule.
  enrichment/   The four tiers, jurisdiction modes, field provenance.
  ontology/     Concepts, edges, bounded expansion.
  retrieval/    Scoping, dense, lexical, fusion, rerank, cache.
  resolution/   Authority, recency, gaps, eligibility. PURE: no IO, no model.
  llm/          LiteLLM gateway, virtual keys, spend. The only package that
                names a provider or a model.
  observability/ structlog config, trace context, OTel setup.
  capture/      Training capture and gated export.

tests/
  unit/         Pure. No database, no network. Mirrors core/.
  integration/  Real Postgres in Docker. No network.
  isolation/    The suite in docs/13-isolation.md. Never deleted.
  golden/       Committed fixtures + expected chunk JSON.
  probe/        The 50-question set. Half held back.
  fixtures/     Real documents only. Never fabricated appetite content.

migrations/     Alembic. One concern per migration.
seeds/          Jurisdictions, LOBs, class codes, ontology seed.
docs/           The specification. You read it; you do not rewrite it.
ops/            Compose, Dockerfile, LiteLLM config, otel collector config.
```

Two rules that the layout exists to enforce:

**`core/` never imports FastAPI, arq or boto3** (boto3 is allowed only inside
`core/storage/`, an explicit import-linter exception). That is what lets the whole
domain be tested without a server, a queue or a cloud account. Enforce it with
an import-linter rule in CI, not by convention.

**`core/resolution/` imports no IO and no `core/llm/`.** If resolution can
reach a database or a model, it stops being deterministic and stops being
exactly testable. A single import is enough to lose that, so the check is
automated.

A package growing past roughly a dozen modules is a sign the boundary is
wrong. Say so rather than adding the thirteenth.

---

## 4. Code rules (CI enforces these)

- **400 lines max per `.py`.** Plan the split at 300.
- **50 lines max per function**, 5 arguments max, complexity ≤ 10.
- **Type hints on every public function.** `mypy --strict` on `core/`.
- **No business logic in `api/`.** A route over 20 lines is wrong.
- **No SQL outside `core/db/`.**
- **Multi-table writes run in one transaction.**
- **Config via Pydantic Settings.** No scattered `os.environ`, no literals for
  model names, thresholds or limits. The one exception: parameters that change
  chunk output for the same bytes are pinned to `CHUNKER_VERSION` (ADR 0051).
- **structlog**, always carrying `trace_id`, `tenant_id`, `source_id`. Never log
  chunk text or client PII at INFO.
- `ruff check` and `ruff format` (not black — one formatter) and `mypy` pass
  before any commit.

**Naming.** DB functions start `fetch_`, `insert_`, `upsert_`, `touch_`,
`delete_`. Model calls start `llm_`. Booleans read as assertions
(`is_quarantined`, `has_legend`).

---

## 5. The LLM gateway

**All model calls go through LiteLLM Proxy. No provider SDK is imported outside
`core/llm/`.** No `boto3.client('bedrock-runtime')`, no `anthropic.Anthropic()`,
no `openai.OpenAI()` anywhere else.

Code asks for a **task**; config picks the model. **The task list lives in
`docs/10-llm-gateway.md` and nowhere else.** It does not include `answer` or
`summarise` — Aravali never produces an answer, and a task that exists in
config is a task someone will eventually call.

Rules: never hardcode a model string outside settings; every call carries
`task` and `trace_id` in metadata; every extraction response is schema
validated and rejected if off-schema; **a fallback must never change the
embedding model**; `vector_store.embedding_model` records which model produced
each vector and `vector_store.embedding_version` records the corpus generation.
Both live on `vector_store` only, as defined in `docs/02-schema.md`.

---

## 6. Testing

- **Unit** — pure functions, no IO.
- **Integration** — real Postgres in Docker, no network.
- **Golden** — committed fixtures and expected chunk JSON. A chunker change
  shows up as a diff someone approves.
- **Probe** — 50 questions with known answers; half held back, never tuned on.

Coverage floor: 90% `core/`, 70% elsewhere. An uncovered branch in
`core/resolution/` is a release blocker whatever the number says.

**The never-deleted tests, and the phase that owns each, are listed once, in
`docs/13-isolation.md`.** There is no second list. A test is never deleted once
written. `make lint` enforces the list: a listed test must exist, and a planned one must exist once PLAN.md marks its phase done.

---

## 7. Evidence first

Before implementing any domain rule — a filing regime, a code mapping, a
monopolistic state, an appointment requirement:

1. Name the source document or authoritative reference.
2. Quote the exact requirement.
3. Name the columns that represent it.
4. Name the code that enforces it.
5. Write the test that proves the behaviour.

If step 1 fails, stop. Add the fact to `docs/verify.md`, leave the field NULL
with a `# VERIFY:` comment, and carry on without it. A NULL that surfaces as
a coverage gap is correct. A guessed value that surfaces as an answer is not.

**A passing test is not evidence that a domain assumption is right.** You can
write a confident test for an incorrect insurance rule and then implement it
correctly. The test proves the code matches the assumption; nothing in the
repo proves the assumption.

**Never silently resolve a conflict between two specifications.** When two
documents disagree:

- stop
- name both locations
- say what each would produce at query time
- propose which should win and why
- wait

`docs/02-schema.md` is canonical for columns, and this file is canonical for
invariants — but a conflict involving either is still worth telling me about,
because it means one of them is wrong.

---

## 8. Working with me

- **Plan before writing.** Anything over ~50 lines: show the file list and
  function signatures first, then wait.
- **One concern per change.** Do not refactor while fixing.
- **Write the test first** for `core/resolution/`, `core/enrichment/`,
  `core/db/`.
- **Never invent carrier appetite content for a fixture.** Fabricated appetite
  data will later be mistaken for real. Ask for a document instead.
  *Exception:* pure unit tests of `core/resolution/` may build in-memory objects
  with obviously fictitious ids ("carrier-A", "rule-1"). They stay in
  `tests/unit/`, never in `tests/fixtures/`, never in a seed or the corpus.
- **Do not add a dependency** without saying what it replaces.
- **Ask when a requirement is ambiguous.** Guessing a jurisdiction rule
  produces a plausible wrong answer, the worst output this system has.
- Unverified domain facts are marked `# VERIFY:` in code and listed in
  `docs/verify.md`. Monopolistic states, filing regimes and code crosswalks all
  qualify.

## 9. Commands

```
make dev      make test     make test-golden    make probe
make lint     make migrate  make seed           make isolation
```

Slash commands: `/audit` before anything else, then `/phase`, `/invariants`,
`/review`, `/probe`, `/newtable`, `/verify`.

Start a fresh repo with `/audit`, not `/phase A`. The largest risk here is not
that you cannot write Python; it is that two documents disagree by a word and
you build something internally consistent and wrong.
