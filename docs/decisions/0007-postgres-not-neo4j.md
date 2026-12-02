# 0007 — The ontology lives in Postgres, not a graph database

**Status:** accepted

The ontology is a graph: `concepts` and `concept_edges`. That does not make it
a graph-database problem.

Traversals are bounded at two hops with a confidence floor. At that depth a
recursive CTE is not the bottleneck. A second datastore would be — its own
backup, its own access control, and its own tenancy story to get right.

Revisit if traversals go beyond three hops or if path-ranking becomes part of
retrieval rather than recall.

Related: NVIDIA's auto-ontology tooling is a candidate for the book-of-business
layer later, not for class ontology. Its multi-tenancy model is unknown and is
a blocking question before any integration.
