# Architecture

## Shape

A modular monolith deployed as two processes, API and worker, sharing one
codebase and one database. Not microservices, deliberately:

- The one-transaction rule would be the first casualty. A document's new
  state lands entirely or not at all; split across services that becomes a
  distributed transaction, and a half-ingested document is the state that
  produces confidently wrong answers.
- The boundaries are not stable yet. Getting one wrong in a module costs an
  afternoon; across a service boundary it costs a quarter.

## The seams that make a later split cheap

| Seam | What it buys |
|---|---|
| `core/` imports no framework | Any module can move behind a process boundary |
| Repositories are the only SQL | Swap a repository for a client, callers unchanged |
| The LLM gateway is one module | Inference moves out by changing config |
| `/v1/retrieve` is a real contract | The retrieval path is already network-callable |

When the split comes it follows what scales differently, not module names:
inference first (GPU, arrives with retriever fine-tuning), crawler second
(own egress, own rate limiting, can fail for hours without touching queries).

Five services sharing one database is not an architecture. It is a monolith
with network calls in the middle.

## Layers and ownership

| Layer | Owns | Must never |
|---|---|---|
| `api/` | Validate, authenticate, serialise | Business logic or SQL. A route over 20 lines is wrong |
| `worker/` | The ingestion pipeline | Serve HTTP |
| `core/` | The whole domain | Import FastAPI, arq or boto3 (boto3 only inside `core/storage/`) |
| `core/storage/` | Object storage and KMS | Be imported by `core/resolution/` |
| `core/llm/` | The only module naming a provider | A model string anywhere else |
| `core/db/` | Models and repositories | Be bypassed by raw SQL elsewhere |
| `core/resolution/` | Conflicts, gaps, placement, underwriting fit | Do IO or call a model |
| `core/assemble.py` | The exact-key queries that build resolution's input bundle | Decide anything |
| FBSPL AI | Model, prompt, refusals, UI | Index documents |

## Data flow

```
sources → crawl → validate → normalise+hash → parse → chunk → hash+diff
   → enrich (4 tiers) → embed → upsert  [one transaction]
                                    ↓
                        Postgres ledger (source of truth)
                                    ↓  projection
                        vector + lexical index
                                    ↓
question → route → scope → hybrid search → rerank → resolve → stream
```

The ledger is the source of truth; the index is a rebuildable projection of
it. That is what makes a failed ingestion run recoverable rather than
corrupting, and an engine change a rebuild rather than a migration.

## Load order

reference → carrier → content → tenant → SOP → ontology → ops.
A migration creating them in any other order fails on foreign keys.
