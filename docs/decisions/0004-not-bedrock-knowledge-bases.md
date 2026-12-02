# 0004 — Not Bedrock Knowledge Bases

**Status:** accepted

Evaluated and rejected for the core corpus.

It does managed chunking, embedding and retrieval well. What it does not do is
the part that makes Aravali work: chunk-level content-addressed diffs, the
two-crawl retirement rule, the 30% halt, supersede-not-overwrite history,
authority ranking across three levels, and index-level tenant partial indexes.

Building those on top of a managed store means owning the hard half anyway
while losing control of the easy half.

Revisit if it gains first-class incremental sync with chunk identity and
per-tenant index partitioning.
