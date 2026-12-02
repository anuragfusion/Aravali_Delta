# 0008 — Exact-match retrieval cache; semantic matching deferred

**Status:** accepted, revisit after Phase E measurement

The cache specified in `06-retrieval.md` keys on a hash of the normalised
question plus the resolved filters, the authority context and the corpus
epoch. Equivalent questions worded differently miss it. That is a real
limitation and it is named rather than hidden.

A safe semantic design exists and is written down here so that it does not
have to be rediscovered:

1. Hard scope gate first — tenant, jurisdictions, carrier, LOB, class codes,
   SOP version, corpus epoch. A candidate that fails this is never considered,
   whatever its similarity.
2. Semantic candidate match **within** the already-validated scope.
3. Validate the candidate's resolved filters and that its chunks are still
   live before serving it.

Scope gate first is what keeps Texas from serving Tennessee: the two differ in
the resolved filter, so they never reach the similarity comparison.

It is deferred because the benefit is unmeasured and the failure mode is
severe. Build the exact-match cache in Phase E, measure the hit rate on the
probe set and on real traffic, and revisit only if the miss rate on
semantically equivalent questions is material. Adding a similarity stage to
chase a hit rate nobody has measured is how the Texas/Tennessee bug gets
introduced on purpose.

The two must stay independently configurable if the second is ever built, so
that it can be switched off without losing the first.
