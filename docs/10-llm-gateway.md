# LLM gateway

Self-hosted LiteLLM Proxy. One module, `core/llm/`, is the only place in the
codebase where a provider or a model string appears.

## Tasks, not models

Callers ask for a **task**. The task-to-model mapping is configuration.

| Task | Why it is its own task |
|---|---|
| `embed` | Changing it invalidates the corpus — see below |
| `rerank` | Latency-critical, small context |
| `extract` | Structured output, cheap model, high volume |
| `classify` | Cheap, batched |

There is no `answer` task and no `summarise` task. FBSPL AI owns answer
generation and calls its own gateway. A task defined here is a task this
codebase can call, and a codebase that can generate an answer eventually
does.

Fallback chains are per task. **`embed` must never have a fallback.** The
test asserting this iterates the task enum and checks the loaded config — not
a hardcoded key name, which passes vacuously if the task is ever renamed. A
fallback embedding model silently writes vectors from a different space into
the same index; every subsequent search is quietly degraded and nothing in
your metrics will say so. If the embedding provider is down, ingestion stops.
That is the correct behaviour.

An embedding model change is a corpus rebuild under a new
`embedding_version`, with both live until cutover.

## Virtual keys

One virtual key per tenant × task, with an rpm limit and a daily budget.
This gives per-tenant cost attribution without threading accounting through
application code, and it caps the blast radius of a runaway loop.

Keys are provisioned on tenant onboarding and revoked on offboarding.

## Spend

Every call writes a spend row carrying `trace_id`, `tenant_id`, `task`,
`model`, token counts and cost. That row is what makes "what does this tenant
cost us" a query rather than an estimate.
