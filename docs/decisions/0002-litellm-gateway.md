# 0002 — LiteLLM Proxy as the single gateway

**Status:** accepted

Five providers (Bedrock, Azure, OpenAI, Anthropic, Gemini) with five SDKs
scattered through the code means five retry semantics, five cost models and no
way to answer "what does this tenant cost us".

Self-hosted LiteLLM Proxy. Callers ask for a task; config picks the model.
One virtual key per tenant × task gives per-tenant budgets and attribution
without accounting code in the application.

Rejected: a hand-rolled abstraction (same work, ours to maintain), and
provider SDKs directly (no attribution, no central budget).

Consequence: one more service to run. Accepted — the alternative is cost
attribution by estimate.

`embed` has no fallback. See 0003.
