# Observability

## One id, end to end

FBSPL AI mints `trace_id` and sends it as `X-Trace-Id`. Aravali mints one only
if absent. It then flows through:

structlog contextvars → every log line → OTel span attributes →
LLM gateway request metadata → `llm_spend` rows → `query_traces` row.

That join is the whole point: given a slow or wrong answer, you can see the
route decision, the filters resolved, the candidates retrieved, the rerank
order, the resolution verdict, the model called and what it cost — in one
query.

## `query_traces`

`trace_id`, `tenant_id`, `question_hash`, `route`, `filters JSONB`,
`scopes_searched`, `candidate_count`, `returned_count`, `chunk_ids`,
`conflicts`, `gaps`, `cache_hit`, `corpus_epoch`,
`timings JSONB`, `outcome` (ok / gap / halt / error), `created_at`.

## What is never logged

- Chunk text or client PII at INFO or above
- Prompts — store a hash, never the text
- Embeddings, at any level
- Tier-3 content, at any level, ever

Logging a prompt is logging a customer's loss history in whatever ends up
holding your logs.

## Alerts worth having

- Ingestion halted by the 30% rule
- Ingestion halted `rows_vanished`: a document that had appetite rows reads none (ADR 0048)
- A source `rows_dropped`: a new document yielded under `rows_fell_ratio` of the previous one's rows
- A source `no_rows`: a live GLOBAL document with no rows that nobody declared prose
- A source `degraded` for 48 hours
- Gap rate for a carrier rising week over week
- p95 TTFT over budget for 15 minutes
- Spend for a tenant over its daily budget
