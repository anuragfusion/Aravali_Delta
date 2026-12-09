# PLAN.md — Aravali build plan

Read `CLAUDE.md` first; it holds the invariants and the code rules. This file
holds what we are building, why, and the order to build it in.

---

## 1. What this is

Insurance agencies place commercial risks with carriers. To do that a producer
has to know which carrier will write a given class of business, in a given
state, for a business of a given size and loss history. That knowledge lives in
carrier appetite guides — PDFs and web pages that change silently, differ by
state, and contradict each other.

Aravali is the retrieval service that holds that knowledge, keeps it current,
and answers questions against it with citations. FBSPL AI owns the model, the
prompt and the user interface, and calls Aravali for grounded chunks.

**What makes this hard, in order of how often it bites:**

1. Carriers change appetite with no version number and no changelog.
2. Appetite is per state. A carrier active in 48 states and restricted in 2 is
   normal, and the 2 are what matter.
3. The most valuable content is in tables, which naive chunking destroys.
4. "We write roofers" and "we do not write roofers" are near-identical to an
   embedding model.
5. An agency's own rules override the carrier's published appetite, and both
   have to be shown.
6. A confident wrong answer costs a submission, a relationship, or an E&O claim.
   An honest "not established" costs nothing.

---

## 2. Three levels of authority, not two

This is the part most easily got wrong. There are three kinds of statement
about what a carrier will write, and they have different authority:

| Level | What it is | Scope | Example |
|---|---|---|---|
| 1 | **Agency SOP** — the agency's own commercial decision | tenant | "Do not submit roofers to Carrier X" |
| 2 | **Carrier-to-agency** — the carrier told *this* agency something | tenant | "We've opened our contractors program to you" |
| 3 | **Carrier published** — the public appetite guide | GLOBAL | "Class X available through Carrier B" (placeholder, not real appetite) |

Level 2 is the one that gets collapsed into the others and should not be. It
carries **carrier authority** but **tenant scope**. A carrier email granting an
agency access to a program, a negotiated appetite expansion, a pilot, or a
loss-ratio-driven pause on new business is all level 2.

### Precedence

- On the **underwriting fact** (will the carrier write it): level 2 beats
  level 3. The carrier's direct word to this agency is newer and more specific
  than the published guide.
- On the **recommendation** (should we submit it): level 1 beats everything.
  The principal's commercial decision stands even when the carrier would write
  the risk.
- **All applicable levels are returned.** Suppressing any of them produces an
  answer the agent cannot act on. If the SOP blocks a carrier that would write
  the risk, say both, with both citations and both dates.

```sql
ALTER TABLE vector_store
  ADD COLUMN authority_type TEXT NOT NULL DEFAULT 'carrier_published',
  -- agency_sop | carrier_to_agency | carrier_published
  ADD COLUMN authority_rank SMALLINT NOT NULL DEFAULT 10;
  -- 100 agency_sop, 50 carrier_to_agency, 10 carrier_published
```

### Why level 2 must never be promoted to GLOBAL

A carrier email to one agency routinely contains terms specific to that agency:
a commission arrangement, a negotiated limit, a pilot offered to them alone.
Promoting it leaks one tenant's commercial position to every other tenant.

Promotion to GLOBAL requires a human at FBSPL confirming the content is a
general bulletin. Nothing promotes automatically. The count of distinct tenants
that received identical content is a hint shown to that reviewer only.

---

## 3. Agency SOPs

An SOP is not one document type. Seven kinds, each behaving differently at
query time, and they are usually mixed inside one uploaded file.

| Kind | Example | Behaviour at query time |
|---|---|---|
| `carrier_preference` | "Do not submit roofers to Carrier X" | Overrides the recommendation; carrier shown with reason |
| `class_restriction` | "We do not write adult entertainment" | Removes the class entirely, with the SOP cited |
| `commission_rule` | "Prefer Carrier A: 15% vs 12%" | Influences ranking — **and must be disclosed** |
| `binding_rule` | "Only principals may bind over $500k" | A warning on the result, keyed to the asking user |
| `submission_workflow` | "Loss runs plus ACORD 125 before submission" | A checklist alongside the answer |
| `service_standard` | "Quote within 48 hours" | Context, not a filter |
| `compliance_rule` | "Never bind E&S without a diligent search affidavit" | A hard warning, never suppressed |

Three design consequences:

**Commission rules need disclosure, not silence.** Ranking carriers by what
they pay the agency, without saying so, is a problem before it is a feature.
Producer compensation disclosure rules vary by state and by whether the
producer is acting as broker or agent — verify before building this, and
default to showing the reason: "ranked first per your agency's carrier
preference" rather than silently reordering.

**SOPs need effective dates.** An SOP written in 2023 that blocks a carrier
may predate a change in that carrier's claims handling. Surface the SOP's date
whenever it overrides a newer carrier statement, and flag overrides older than
18 months for review.

**SOPs are chunked by rule, never by size.** One rule per chunk, with its
`sop_kind`, its scope (business unit, line, class, carrier) and its date. A
character-based splitter cutting a rule from its exception produces two chunks
that are each individually wrong.

The `sop_rules` columns are defined once, in `docs/02-schema.md`. Do not
restate them here or anywhere else. What matters at this level is the
behaviour: a rule carries a `directive` (prohibit / prefer / require / warn), a
`reason` the producer can read, an `effective_from`, a `review_by`, and a
`superseded_by` pointer — SOPs supersede, they do not get edited in place.


### A trap worth naming

A producer will upload a carrier appetite PDF into their own tenant. It is now
tier 2 content with SOP-level authority, and it is probably two years out of
date. Classify on ingest: carrier material inside a tenant is `authority_type = 'carrier_to_agency'` only
if it is addressed to this agency **and a human has confirmed it**; before that
it is quarantined. Otherwise it is a stale copy of GLOBAL and is quarantined
with a reason (not indexed), per `docs/02-schema.md`.

---

## 4. Phases

Each phase states its goal, what to build, its tests, and what "done" means.
Do not start a phase until the previous one's tests pass.

**Phases done (read by `ops/checks/never_deleted.py`):** A, B, C, D, E1

A phase is added here only when all three gates pass; F, D2 and E2 are not yet.

### Phase A — Foundation

**Goal:** a repo where the rules are enforced and the schema exists.

**Build**
- Docker Compose: Postgres 16 + pgvector ≥ 0.8.0, **two Redis instances**
  (`redis-queue` noeviction, `redis-cache` allkeys-lru, per
  `docs/12-infrastructure.md`), LiteLLM Proxy with its own config and spend
  schema, MinIO and a KMS stub, and two workers (`worker-tenant`,
  `worker-global`).
- The JWT contract (issuer, JWKS, audience, claims) and the HNSW/RLS benchmark
  spike (`docs/12-infrastructure.md`), each ending in an ADR.
- FastAPI in `api/`, worker entrypoint in `worker/`, packages under `core/`.
- Pydantic Settings with `TASK_MODELS` typed config.
- `core/llm/` gateway: task-to-model routing, virtual key provisioning, spend
  rows. No provider SDK outside this package. `embed` has no fallback.
- Observability spine end to end before there is anything to observe:
  `X-Trace-Id` in, structlog contextvars, OTel spans, the id carried into
  gateway metadata and spend rows. Retro-fitting this is painful; it costs
  almost nothing now.
- RLS policies on every tenant-scoped table, with `SET LOCAL app.tenant_id`
  inside the transaction, and the first four tests from
  `docs/13-isolation.md` including the pooled-connection case.
- Alembic, Makefile, CI running ruff check, ruff format, mypy strict on `core/`, plus the
  file-length and complexity checks.
- Full schema exactly as `docs/02-schema.md` specifies: reference, carrier,
  content, tenant, ontology, ops. That file is canonical. If this plan and
  that file disagree about a column, that file wins and the disagreement is a
  bug to report, not to resolve silently.
- Seed: 56 US jurisdictions including territories, 13 Canadian.
  `private_market` and the per-line filing regimes left NULL and marked
  `# VERIFY:` (see `docs/verify.md`). There is no `wc_monopolistic` column;
  the concept is broader than workers comp and lives on
  `jurisdiction_line_rules`. Class code systems live in `class_codes.system`,
  not on the jurisdiction row.

**Tests**
- CI fails a file over 400 lines and a function over complexity 10.
- Every foreign key enforced; migrations run forwards and backwards.
- Jurisdiction counts correct; a tenant row cannot have a null `tenant_id`.
- A trace id survives API → worker → gateway → spend row, provable in one
  query.
- A pooled connection does not inherit the previous request's tenant context.
- `embed` has no fallback configured; a test asserts the config, not the code.
- Redis down: queries degrade, they do not fail. The `redis-queue` instance is
  `noeviction`; `redis-cache` is `allkeys-lru`.

**Done when** `make dev`, `make lint`, `make test` and `make seed` all pass on
an otherwise empty project.

---

### Phase B — Delta engine

**Goal:** the pipeline knows what changed, with no model involved.

**Build**
All of this lives in `core/hashing/` (CLAUDE §3: normalisation, hashes and the
three-way diff). There is no `core/ingest/`.
- `core/hashing/normalise.py`: strip nav, footers, page numbers, rotating
  banners, session tokens; collapse whitespace; preserve order.
- `core/hashing/hashes.py`: `raw_hash`, `content_hash`,
  `chunk_hash` exactly as `docs/02-schema.md` defines it: normalised text,
  a 0x1F separator, then the ordinal-free `stable_path`.
- `core/hashing/delta.py`: three set operations against the ledger's live rows.
  `to_retire` is a candidate set, never an action. Raise `HaltForReview` above
  30% (with the minimum-count floor from settings).
- `core/db/repositories/`: ledger, sources, documents. Transactional upsert.
- `ingestion_runs` written for every run, including the ones that do nothing
  (these were called `crawl_runs` and `doc_versions` in earlier drafts).

**Tests**
- Identical input, identical hash. A cosmetic banner change produces an
  identical content hash.
- A chunk whose text and path are unchanged but whose position moved is
  recognised as unchanged.
- The 30% halt fires and writes nothing.
- A single crawl never deletes; two confirming crawls do.
- A quarantined replacement never retires its predecessor (it is marked stale).
- Parser-version change between two absences resets the count.
- (The withdrawal-indexes-immediately test moves to Phase D2: it needs polarity
  classification and the status writer.)
- Supersession: the old row keeps its lineage and `revision` increments.

**Done when** a document can be ingested twice with zero writes on the second
run, and an edited document writes exactly one new chunk.

---

### Phase C — Parsing and chunking

**Goal:** tables survive.

**Build**
- `core/chunking/parse.py`: pdfplumber to ordered blocks tagged heading,
  paragraph, table, list; page number and bounding box on each.
- `core/chunking/tables.py`: legend discovery; linearise each populated cell
  into a standalone statement; keep the grid as a parent chunk; carry header
  rows across page breaks; quarantine a coded table with no legend.
- `core/chunking/split.py`: prose at 512 tokens, 64-token overlap. Underwriting
  rules chunked by rule, never by size.

**Tests — golden fixtures, committed**
- A multi-state appetite matrix: every populated cell produces one statement
  carrying both axis labels.
- A matrix whose legend is on another page: found and attached.
- A coded matrix with no legend: quarantined, nothing indexed.
- A table spanning three pages: header carried forward.
- An underwriting rule of 700 tokens: not split.

**Done when** the golden fixtures pass and a diff to any of them requires
human approval.

---

### Phase D — Enrichment

**Goal:** chunks are findable, and unknown stays unknown.

**Build**
- `core/enrichment/tier1_structural.py` — inheritance from the source row and
  the parser.
- `core/enrichment/tier2_dictionary.py` — jurisdiction gazetteer and expansion
  (`explicit_inclusion`, `explicit_exclusion`, `all_except`,
  `varies_unspecified`, `unknown`); class code patterns.
- `core/enrichment/tier3_classifier.py` — `classify` task: document_kind,
  polarity, conditionality; enum output, verbatim span required, `unspecified`
  emitted freely. Batched 20 rows per call for table-heavy documents, each
  carrying its chunk id.
- `core/enrichment/tier4_llm.py` — `extract` task, only for fields tiers 1–3 left
  empty (this is 05's tier 4). The lexical field `text_for_bm25` is produced
  deterministically at tier 1, not by a model.
- The task list stays in `docs/10-llm-gateway.md` (`embed`, `rerank`, `extract`,
  `classify`). `extract_appetite` / `extract_predicates` are functions that call
  the `extract` task, not new tasks.
- Metadata-only re-enrichment (`docs/02-schema.md`) for chunks whose expansion
  was blocked, run when a reference value is verified.
- Quarantine when **enrichment failed to determine a value — including
  failing to determine a mode**. Not when a value is legitimately empty.
  An empty `jurisdictions` with mode `unknown` is a determined result and is
  indexed; a chunk where enrichment errored has no mode and is quarantined.
  The required set depends on `chunk_kind` and, for SOPs, on `sop_kind`: a
  carrier-less SOP ("we write no adult entertainment, anywhere") is valid and
  must not be quarantined, or the prohibition silently stops applying..

**Tests**
- "All states except HI" expands to 50 codes — states and DC only, never the
  territories — with the exception recorded.
- "Varies by state" expands to zero codes and sets the mode.
- "All non-monopolistic states" expands from the reference table **only when
  that reference value is verified**. While `private_market` is NULL the
  expression is preserved unexpanded and the scope is unresolved. See
  `docs/05-enrichment.md`. A NULL is never read as false.
- An off-schema model response is rejected, never coerced.
- A tag with no evidence span is dropped.
- A missing required field quarantines rather than writing nulls.
- A 42-chunk document with one changed chunk makes exactly one `classify` call
  and one `embed` call (2 gateway calls; `extract` is 0 when tiers 1–3 filled
  every field).

**Done when** the call count per ingestion run is proportional to what changed,
not to document size.

---

### Phase D2 — Structured extraction

**Goal:** `appetite_rows` and `carrier_jurisdiction_status` have a producer.

Without this phase the structured path — called the single largest latency
win in `docs/06-retrieval.md` — reads empty tables, Phase F's resolver has no
structured input, and gaps are computed from what retrieval happened to
return. That last one is the worst outcome in the system: a false
"no appetite established" caused by an ANN miss, indistinguishable from a
real gap.

**Build**
- Chunk → row mapping for `chunk_kind = 'table_row'`, keyed on the row's own
  content, not its ordinal.
- `extract_appetite` through the gateway, constrained JSON, every field
  carrying `{value, method, confidence, evidence_span}`.
- Withdrawal handling: a chunk stating withdrawal writes a
  `carrier_jurisdiction_status` row with `status='withdrawn'` and its own
  `effective_from`, closing the prior row. It does not delete. Owns
  `test_withdrawal_indexes_immediately`.
- Measure extraction recall on the real fixtures before Phase F: a gap is only as
  trustworthy as the structured rows (`docs/07-resolution.md`).
- Tenant-scoped rows for carrier-to-agency material, with `authority_type`.

**Tests**
- A table fixture produces exactly the expected rows, no more.
- An ambiguous cell produces `unknown` with a low confidence, never a guess.
- A withdrawal closes the prior row rather than deleting it.
- Every row traces to a `source_chunk_id` and an evidence span.
- Fixtures use real documents. **Never fabricate appetite content** — a
  fabricated fixture becomes a real-looking answer the moment someone forgets
  it was a fixture.

**Done when** the structured endpoint answers "does X write Y in Z" from SQL
alone, with a citation, on the seed corpus.

**Status (2026-12-04): producer done, three items open.** Closed for now, not finished.

Done (ADR 0027, 0028; migrations 0023, 0024):
- Chunk → `appetite_rows` mapping, all five jurisdiction modes, six levels
  (`not_applicable` included), every row traced to `source_chunk_id`.
- `documents.can_express_decline` computed at ingest; level-2 rows go live
  with their chunk on human confirm.
- Matrices use no model; the vision reader runs only on unrecognised layouts
  (bake-off: `docs/reports/2026-12-04-vision-reader-recall.md`).

Open:
1. **Withdrawal handling** (`carrier_jurisdiction_status`, and
   `test_withdrawal_indexes_immediately`). Needs a real withdrawal document first
   (evidence-first); nothing is built.
2. **Independent extraction recall.** The bake-off scored against the chunker,
   not a person. Needs a human reading pages from guides the chunker reads zero
   from (Markel, EMC, QBE, Builders Mutual).
3. **"Done when" on the seed corpus.** The dev corpus is empty (network fault);
   re-seed on a working network, then check the SQL answer with its citation.

Phase E may start without these; its recall@5 gate (E2) still needs the owner's
held-back probe questions.

---

### Phase E — Retrieval

**Goal:** the right chunk is reachable, and the wrong state never matches.

**Build**
- `core/retrieval/filters.py` — country and lob as partitions; jurisdictions
  and class codes as array predicates. A chunk with
  `jurisdiction_mode in ('unknown','varies_unspecified')` can never satisfy a
  jurisdiction filter.
- `core/retrieval/hybrid.py` — dense via pgvector HNSW with
  `iterative_scan='relaxed_order'`, lexical via tsvector, fused with RRF k=60.
- `core/retrieval/scope.py` — GLOBAL and tenant searched in parallel and
  merged; exact scan under 10,000 tenant chunks.
- `core/retrieval/rerank.py` — cross-encoder, 50 down to 8.
- Per-stage latency recorded on every response.

**Tests**
- The same query under two tenants: identical GLOBAL chunks, zero crossover.
- An exact class code hits at rank 1.
- A paraphrase of an appetite sentence finds the right chunk in the top 5.
- An unknown-jurisdiction chunk never satisfies a state filter.
- A selective filter still returns `k` results (the `iterative_scan` case).

**Caveat on the gate:** with about 25 held-back questions the interval around
0.90 is wide, and the BM25 baseline below is self-authored and uncited. Report
the interval, and report BM25-alone beside the system.

**Done when** recall@5 on the probe set is above 0.90 with **no generative
LLM in the retrieval path**. To be unambiguous: the embedding model and the
cross-encoder reranker are both expected and allowed — they are retrieval
components. What is not allowed is an LLM deciding what to retrieve, rewriting
the query, or filling a gap. Resolution stays deterministic code either way.

---

### Phase F — Resolution

**Goal:** the answer is decided by code, not by the model.

**Build** — `core/resolution/`, pure functions, no IO, no model calls.
- `authority.py` — the three levels and their precedence.
- `jurisdiction.py` — implements the ordered list in `docs/07-resolution.md`
  exactly. That file is canonical for precedence; do not restate the order
  here or derive a second one. No coverage produces a gap.
- `fit.py` — underwriting fit: predicates against the submission profile,
  returning fits, outside or not_evaluable with a reason (ADR 0029).
- `placement.py` — `placement_status(tenant, jurisdiction, lob, paper)`:
  licence, appointment and line of authority as three fields (ADR 0029).
- `core/assemble.py` (outside `core/resolution/`) — the exact-key queries that
  build the input bundle.
- `sop.py` — SOP rules applied by kind, with disclosure on commission rules.
- `multistate.py` — decompose by jurisdiction, return a carrier-by-state
  matrix, lead with the intersection.

**Tests — write these first**
- Every branch of precedence, including a national statement existing and the
  state statement not.
- SOP blocking a carrier the guide would write: both returned, both cited.
- Carrier-to-agency content beating GLOBAL on the fact but losing to the SOP
  on the recommendation.
- An SOP older than 18 months overriding a newer carrier statement: flagged.
- A commission-driven ranking always carries its disclosure.
- Two-state submission: per-state results plus the intersection; a licence gap
  in one state does not suppress the other.

**Status: code-complete, domain gate pending (not done).** F1 and F2 built (`authority`, `jurisdiction`, `gaps`, `placement`, `fit`, `sop`,
`multistate`, `core/assemble.py`, `core/db/repositories/resolution_inputs.py`); `core/resolution/` has
100% branch coverage. Engineering and architecture gates pass; the domain gate waits on the probe
harness (E2: owner's held-back questions). Open: the state carve-out verdict (ADR 0029 item 18) and the
`/v1/retrieve` wiring that calls resolution (Phase G).

**Done when** no resolution decision anywhere depends on a prompt.

---

### Phase G — API and isolation

**Goal:** a tenant cannot reach another tenant's data by any route.

**Status: code-complete, domain gate pending (not done), like F.** G1 (agency read endpoints): `POST /v1/retrieve`
and `GET /v1/carriers/{id}/appetite`, with resolution, carrier discovery under a reported cap, citations,
a keyed `cache_token` and the every-endpoint isolation test (ADR 0030). G2a (auth, ADR 0031), G2b (tenant
onboarding and offboarding, ADR 0034), G2c (documents, jobs, changes, release of a halted run) and G2d
(GLOBAL ingest trigger) are built (ADR 0037). The end-of-G invariant audit and review ran on 2026-12-07; their
findings are fixed or logged in docs/verify.md. Open: a cross-tenant ops view of operational metadata only.
Submissions are deferred (no profile producer). The domain gate waits on the held-back probe set: part A
(abstention cases, from the owner) and part B (real producer questions, from someone who has not seen the
system).

**Build**
- `POST /v1/retrieve` per the contract, plus documents, jobs, submissions,
  changes, carriers, tenant deletion.
- Tenant from a signed JWT claim only. Row-level security active with
  `app.tenant_id` set per request.
- Deletion cascade with a per-store receipt.

**Tests**
- A token for tenant A cannot retrieve tenant B's chunks even when the body
  asks for them.
- RLS blocks the query if the application layer forgets its filter.
- A GLOBAL write from an agency role is denied.
- Tenant deletion leaves zero rows across every store and produces a receipt.

**Done when** the isolation suite passes with two seeded tenants, and is run on
every onboarding.

---

### Phase H — Agency content

**Goal:** SOPs and carrier-to-agency material behave correctly.

**Build**
- SOP ingestion: chunk by rule, classify `sop_kind`, extract scope and
  directive into `sop_rules`.
- Carrier-to-agency classification on upload: is this addressed to this agency,
  or a stale copy of a public guide?
- The review queue: classified-but-unconfirmed items, with accept, reject and
  "this is general, propose for GLOBAL".
- Promotion to GLOBAL: **human confirmation only.** Nothing promotes
  automatically. A duplicate-content count may be shown to the reviewer as a
  hint, computed from per-tenant content hashes and reported as a number only
  — never naming the tenants, which would be a cross-tenant disclosure
  delivered through a review screen. The count is also a weak signal: a
  carrier's standard commission schedule and a network-wide pilot are both
  identical across agencies and neither is general.

**Tests**
- A carrier PDF uploaded into a tenant is quarantined, not indexed, and the
  producer is told GLOBAL already holds it.
- An unconfirmed level-2 item is quarantined and carries no rank.
- A carrier email addressed to one agency never reaches GLOBAL automatically.
- Identical content from three unrelated tenants surfaces a promotion proposal.
- An undated SOP is accepted but flagged; a dated one drives staleness warnings.

**Done when** an agency can upload a mixed document containing SOP rules and a
carrier flyer, and each part lands with the right authority.

---

## 5. What not to build yet

| Not yet | Why | Revisit when |
|---|---|---|
| Web crawler | Fragile; 30 PDFs prove the pipeline | Phase C passes |
| Email connector | No Graph or mailbox consent | Consent exists |
| Bedrock Knowledge Bases | No chunk-level delta hashing | Never, for the ledger |
| Ontology graph | Needs real extracted concepts | After Phase D |
| ADR 0028 extraction schema, the unbuilt part (ADR 0047): `size_bands` kinds, `size_segment`, `completeness_note`, `meaning_text`, conditionality kinds, document `lob_scope` | Answer is less complete, not wrong; each is a column or a field plus a reader | **Review date: after Wave 2 ships**, then built or removed from the spec, nothing else (ADR 0047) |
| Row-level `review_reasons` (ADR 0047 bucket 3) | Not a backlog item: it is the place "I do not know" goes. Fix before the above | Next, needs a plan |
| Canada content | Carry the column, not the content | Launch decision |
| Book-of-business analytics | Different problem, different tool | After Phase G |

---

## 6. Probe set

Fifty questions with known answers, written before the system works, half held
back and never tuned against. Write each by naming the mistake you fear, then
the question that exposes it. Six to start:

1. A class a carrier explicitly writes, in a state it explicitly names.
2. The same class in a state nothing on file mentions — expect a coverage gap.
3. A class a carrier explicitly excludes — expect the exclusion, not a near miss.
4. Workers' compensation in a monopolistic state.
5. A question whose answer is in a matrix cell, not in prose.
6. A carrier whose only source is third-party — expect nothing.

Baselines to beat rather than rediscover: 90% recall@1 with BM25 alone, and
roughly 12% hallucination with most declines followed by unsourced speculation.
Both from self-authored probes, so a floor rather than a benchmark.
