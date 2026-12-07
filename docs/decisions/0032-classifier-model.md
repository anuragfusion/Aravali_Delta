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

### Result (2026-12-07, run 01a25056-628f-757c-aab7-cd4eccdb5a8a, CNA small-business guide, batch 20)

| classifier | batch | live | quarantined |
|---|---|---|---|
| nemotron-nano | 20 | 56 | 22 |
| nemotron-nano | 8 | 75 | 3 |
| **Kimi K2.5** | **20** | **76** | **2** |

One ingest took 113 s. Hand check against the rendered page 2 of the PDF (Painting, Electrical,
Plumbing, Concrete, Paving, Flooring, Countertop, Garage, Dental, about 36 cells): every row in
`appetite_rows` matches the printed mark under the ADR 0027 wording table (check = target, X =
restricted, `*` = restricted, `*/check` = unknown). Dental offices: all four lines target, as printed.
That table is itself an unconfirmed working default, so this proves the pipeline, not the mapping.

What the check did NOT clear:
- Appetite rows come from the deterministic table read, not from the classifier. The classifier tags
  the chunk (kind, polarity, conditional). **66 of 67 appetite chunks are tagged `polarity=target`**,
  including 19 whose own text also says "Selectively or not written". A chunk-level polarity cannot be
  right for a chunk with mixed columns; nothing downstream should read it as the row's appetite.
- Both quarantined chunks are mixed-column chunks with the `*` legend ("Potential P&C program
  capability"): Kimi returned one tag PER COLUMN for one chunk id (target, target, target, avoid), the
  schema allows one. Code rejects it, correctly. Open: a prompt or schema change for multi-column chunks.
- The worker image still has the pre-5fe9b84 code, so the quarantine reason shows `classifier`, not the new
  `classifier_row_skipped`. Rebuild the image to get the three reasons.
- One document, one carrier, one run.

## Addendum (2026-12-07, Chubb small-business): runaway replies are random

On the real Chubb guide (82 chunks) one ingest took 699 s and made over 200 gateway calls. The same 8 chunks,
sent 8 times at temperature 0, gave 7 normal replies (389 to 598 tokens, 8 rows) and one valid-JSON reply of
71 tags (3,661 tokens, 40.8 s); at temperature 0.2, 1 of 8 gave 17 tags. So it is provider-side randomness,
not the input, and not fixed by temperature. Decisions:
1. A reply with more tags than rows is an off-schema failure (`classifier_reply_oversized`), not a set of
   answers to pick from.
2. A failed batch (off-schema, truncated or oversized) is asked again WHOLE once, at the top level only,
   before it is halved: when the failure is random one extra call fixes it, and halving costs two or more.
   A row that fails every time still ends quarantined after one bisection.
3. `classify_max_tokens` stays 2000. Raising it to 8000 only lets a runaway run past Bedrock's ~30 s silence
   limit (the 71-tag call took 40.8 s), which fails the whole run instead of one batch.

