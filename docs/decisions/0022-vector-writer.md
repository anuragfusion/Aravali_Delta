# 0022. The vector writer

## Decision
**Live means a vector.** A chunk goes live only together with its `vector_store` row, in the same
transaction, on both paths that make a chunk live.

- **Ingest.** Embeddings are made before the transaction, only for chunks that will be live and are not
  already stored (`core/enrichment/embed.py`). A chunk that would be live but has no vector is
  quarantined `enrichment_missing: embedding`, which the existing retry path picks up; its live
  predecessor stays live and is marked stale. Vector rows are written after the epoch bump, so each
  carries the epoch the run produced. An embedding outage raises before the transaction, so nothing is
  written (`embed` has no fallback, ADR 0003).
- **Level-2 confirm.** `core/review.confirm_chunk` embeds first, then makes ONE database call:
  `review_confirm_chunk` now takes the vector and returns `no_vector` (changing nothing) without one.
  If the embedding service is down the chunk stays unconfirmed (502). There is no window in which a
  confirmed chunk is live and unsearchable, which would have been silent: the answer would fall back to
  a published guide and look correct. A chunk whose scope was never decided answers `no_scope` (409).
- **One writer for the row.** `write_chunk_vector` (migration 0021) builds the row FROM THE LEDGER ROW:
  scope, mode, authority, carrier, class codes, appetite. Ingest and confirm call the same function, so
  they cannot write different metadata, and it raises if the chunk is missing.

**`scope_resolution`** replaces `is_expandable_scope` (decided by the owner). Three states, because
only one of them is work that can be redone: `expanded`, `blocked_on_reference` (the chunks to re-run
the day a `private_market` value is verified) and `unknown`. A scope blocked for want of a line of
business is `unknown`, not `blocked_on_reference`: verifying a value would not unblock it. A CHECK ties
`expanded` to a non-empty array. Enrichment decides it (`provenance.scope_resolution`); a chunk with
none, or one that disagrees with its array, is quarantined in code before the database would refuse it.

**Embedding identity comes from settings.** `embedding_model` and `embedding_version` are recorded on
every vector. The version is OUR corpus generation. The model is checked at worker startup against the
gateway: a call's response and the spend row carry only the alias (`embed`), so they cannot prove the
model; `GET /model/info` lists the real one (`ollama/bge-m3`), and a mismatch fails the worker before it
writes a vector. `llm_embed` is unchanged. `embedding_model` defaults to blank (model names never live in
code, enforced by a test); a blank value is refused wherever it would be recorded, so commands that do
not embed, like migrations, do not need it. Existing `.env` files need `EMBEDDING_MODEL=ollama/bge-m3`.

**What is embedded and searched.** The heading path plus the text (since generation e2, led by the guide's label: ADR 0053). The lexical field is built with the
`english` text-search configuration, so "roofing" matches "roofer" (6-retrieval): a recall arm should
stem. Numeric tokens such as class codes are not stemmed, and codes are filtered structurally through
`class_codes`, not searched. Both are tuned at the Phase E probe.

**Also fixed.** Class-code systems are stored upper case (`NAICS:238160`) as docs/02 says; D1 had
stored lower case. `appetite` is NULL when the classifier said `unspecified` (never the word `unknown`).

## Not here
The backfill sweep (an embedding-model cutover, or repairing a chunk that lost its vector), the HNSW
index (Phase E measures first), and `appetite` from structured extraction.
