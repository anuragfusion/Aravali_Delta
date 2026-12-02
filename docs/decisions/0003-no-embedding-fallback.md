# 0003 — The embedding task has no fallback chain

**Status:** accepted

A fallback embedding model writes vectors from a different space into the same
index. Search then degrades silently: no error, no alert, and the metrics most
teams watch cannot see it.

If the embedding provider is down, ingestion halts. That is correct — a halted
pipeline is visible and recoverable; a poisoned index is neither.

An embedding model change is a corpus rebuild under a new `embedding_version`
with both generations live until cutover, not a config flip.
