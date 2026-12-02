# 0011: Tenant-supplied models (bring your own model)

Status: accepted (Phase A+). Scope: `extract` and `classify` only.

## Decision

A tenant may register models of its own from a fixed catalog (`ops/model_catalog.yaml`),
supply its own provider key, keep several saved models per task, and switch the active one or
remove any of them at any time.

- **The key never lives in Aravali.** It is sent once to LiteLLM (`/model/new`), which stores it
  encrypted with `LITELLM_SALT_KEY`. Aravali stores only a tenant-named alias and LiteLLM's model
  id in `tenant_models`. Verified by hand 2026-12-02: the key comes back encrypted, `/model/info`
  does not return it, and the model survives a proxy restart.
- **Only catalog models.** No free-text model names and no free-form URLs. Azure's base URL
  must end in `.openai.azure.com`.
- **One active model per tenant and task**, enforced by a partial unique index. No active row
  means the default alias.
- **Resolution is deterministic code** (`LlmGateway`): active tenant alias if there is one, else
  the default. Never for `embed` or `rerank`, never for `GLOBAL`.
- **No fallback on failure.** If a tenant's own model errors, the call fails. Falling back to our
  model would send their data to a provider they did not choose. Removing or deactivating a model
  is a deliberate act and returns the task to the default.
- **A resolver failure fails closed** (the call errors) rather than silently using the default.
- **Verify before saving.** Registration is followed by a one-word test call. A failed test
  removes the model from LiteLLM and stores nothing.

## Why not embeddings
Vectors from different models are not comparable, and GLOBAL is embedded once. A tenant-owned
embedding model would need its own index and could not search GLOBAL (ADR 0003).

## Known limits
- Calls still authenticate to LiteLLM with the master key (see `core/llm/client.py`). Isolation
  between tenants therefore rests on the resolver reading `tenant_models` under RLS, and is
  tested in `tests/isolation/test_tenant_models.py`. Per-tenant virtual-key enforcement is later.
- Removing every model of an offboarded tenant is part of Phase G offboarding.
- Whether OpenAI, Azure, Google, Anthropic or AWS terms allow processing a tenant's content under
  the tenant's own account is a contract question, not verified (`docs/verify.md`).
- The catalog proves LiteLLM knows a string, not that a tenant's account can use it.
