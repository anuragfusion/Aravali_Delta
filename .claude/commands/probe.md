---
description: Run the probe set and diagnose failures in the right order
allowed-tools: Read, Grep, Glob, Bash(make probe), Bash(pytest:*)
---

Run `make probe` and report recall@5, answer accuracy, hallucination rate and
clean refusal rate.

For each failing probe, diagnose in this order and stop at the first level that
explains it:

1. Was the right chunk in the index at all? Query the ledger directly. If not,
   this is parsing, chunking or quarantine — no retrieval change will help.
2. Was it retrieved? Run retrieval alone. A miss here is the retriever, the
   filters, or a missing enrichment tag — most often a jurisdiction that was
   never expanded.
3. Did it survive reranking? Rank 3 becoming rank 40 is a reranker problem.
4. Did resolution mishandle it? A conflict resolved wrongly, or a coverage gap
   not emitted, is a deterministic bug.
5. Only now, the prompt or the model.

Most failures resolve at 1 or 2. Say which level each failure sits at before
proposing any fix.
