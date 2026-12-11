# ADR 0053: the guide's label leads every embedded chunk, embedding generation e2 (2026-12-11)

Status: **accepted on branch `shubham`, 2026-12-11 (owner ruling the same day: try it, keep what
measures best); final when merged to main.** Amends what ADR 0022 says is embedded. The lexical
field, the model and the dimension are unchanged.

## Why

The answer-accuracy test (`ops/retrieval_eval.py`) found that most answers it missed with the carrier
filter alone were stored whole but ranked below other chunks of the same carrier. The clearest case is
The Hartford: its industry flyers share one template, so the manufacturers flyer's "Definition" box
("Maximum Property Values $10M per location") reads almost exactly like the restaurant flyer's, and its
state guides share their class lists. Nothing in a chunk's own heading or text says which guide it
belongs to, so a question naming the guide's subject ("for a manufacturer") cannot pick it out:
14 of the manufacturers flyer's 19 development questions were answered by other Hartford guides.

## Decision

1. **What is embedded is the guide's label, then the heading path, then the text.** The label is the
   carrier's name and the guide's first-page title (`core/enrichment/guide_label.py`): the heading of
   the first prose section that has one, in reading order, at most 90 characters. A part not known is
   left out. The lexical field stays the heading path and the text.
2. **It is a new embedding generation, `e2`** (`Settings.embedding_version`). Vectors of `e1` are left
   where they are and are never read under `e2`; nothing mixes the two.
3. **`ops/reembed.py` gives live chunks their `e2` vectors**, per GLOBAL carrier the operator names (or
   `--all-global` on purpose): embedded with their guide's label, written through `write_chunk_vector`,
   the carrier's corpus epoch moved once per source. Idempotent. Run it on any database before reading
   it under `e2`; a reader switched first finds no vectors.
4. Ingest and re-enrichment embed new chunks with the same label. A chunk whose text is unchanged keeps
   the vector it has; if a guide's title changes, its unchanged chunks keep the old label until a
   backfill at a new generation.

## Measured

On a copy of the local corpus (chunker c14, enrichment e5, every live chunk backfilled to `e2` by
`ops/reembed.py`), 361 questions with known answers:

| Recall@5 | Carrier filter | State (US-TX) and unstated chunks (ADR 0052) |
|---|---|---|
| Development, `e1` | 68.5% | 66.9% |
| Development, `e2` | **75.0%** | **72.8%** |
| Held back, `e1` | 67.8% | 65.5% |
| Held back, `e2` | **76.8%** | **75.1%** |

Recall@1 with the carrier filter went from 40.2% to 58.7% (development) and from 38.4% to 52.0% (held
back). The questions were written by the builder from the facts, not by producers; the Phase E probe
with producers' questions is still to come (`docs/verify.md`).

## Rejected, or not now

- **The file name in the label.** Tried: with it, Recall@5 was 77.2% (development) and 78.0% (held
  back), one to two points above the title alone. The ingest does not have the source's address, and the
  first-page title carries the guide's subject.
- **A cross-encoder reranker over the top 50** (`BAAI/bge-reranker-v2-m3`, Apache-2.0 per its model
  card, run locally). Alone it lifted Recall@5 to 72.8% / 75.7%; on top of the label it added 2.2 and 1.1
  points (77.2% / 78.0%), with development Recall@1 slightly down (58.7% to 58.2%) and held-back up (52.0%
  to 59.3%). It costs a new service and about 2.4 seconds a question on this machine's GPU (more on a CPU),
  against the latency budget of docs/06. Not now; ADR 0023 keeps reranking for E2.
- **256-token prose chunks instead of 512** (overlap 32). Measured at `e2` with the label: Recall@5
  73.4% (development) and 74.6% (held back), against 75.0% and 76.8% at 512; Recall@1 55.4% and 53.7%,
  against 58.7% and 52.0%. Slightly worse, and it would replace most prose chunks at release.
- **Embedding the label into the lexical field too.** Not measured; one change at a time.
