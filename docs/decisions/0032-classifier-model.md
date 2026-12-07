# ADR 0032: the classifier is Kimi K2.5, batch size back to 20

Status: owner-approved 2026-12-07. Config change only; no code reads a model name.

## Measured (the first 20 chunks of the CNA guide, one call per model, max_tokens 4000, temperature 0)

| model | rows answered of 20 | completion tokens | finish |
|---|---|---|---|
| nemotron-nano (was `classify`) | 1 | 192 | stop |
| nemotron-super (was `classify-fallback`) | 20 | 3,246 | stop |
| Claude Haiku 4.5 | 18 | 992 | stop |
| Kimi K2.5 | 20 | 988 | stop |

Per useful row: nano 192 tokens, Kimi 49, before counting re-asks. One document, one call each, and
this counts answers given, not answers right (see the accuracy check below).

## Decisions

1. `classify` = Kimi K2.5, `classify-fallback` = Haiku 4.5 (`ops/litellm/config.yaml`).
2. **Nemotron-super leaves the chain.** It is right but needs 3,246 tokens, past `classify_max_tokens`
   (2,000, now reported as `classifier_output_truncated`) and into Bedrock's ~30 s silence limit. A model
   that works but times out is worse than one that skips two rows.
3. **`classify_batch_size` returns to 20.** 8 hid nano's row skipping (re-asks drained more of 8 than
   of 20); the cause is gone, so the workaround goes. A smaller batch must not be reintroduced to quiet a
   model that skips rows: fix the model.
4. A fallback must still never change the embedding model (unchanged).

## Accuracy check

Quarantine count falling is not success: a skipped row is visible, a wrong tag is not. The result of
the hand check against the rendered PDF page is recorded in the section below.
