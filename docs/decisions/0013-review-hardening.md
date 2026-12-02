# 0013: Hardening from the 2026-12-03 reviews

Status: accepted. Closes the findings of the `/invariants` and `/review` passes after Phase B.

- **Request path sees only live facts (0017).** A quarantined level-2 fact still stores rank 50,
  so row-level security hides non-live facts (and their predicates) from `aravali_api`. The tenant
  worker still sees its own, because it quarantines, reviews and promotes them.
- **Ontology edges carry a review status (0018, invariant 8).** Born `proposed`; `curated` needs a
  named reviewer and time (CHECK); the ontology writer role cannot set status or review columns.
  Promotion is a human act through a reviewer path that does not exist yet. Retrieval (Phase E)
  must expand over `curated` edges only unless a later ADR says otherwise.
- **Cache keys are typed (invariant 14).** `core/retrieval/keys.py` `CacheKeyInputs` has every
  field of the docs/06 list, all required, plus the epoch of every scope read. `cache_key`
  accepts nothing else, and refuses a key that lacks the tenant's own epoch, or `include_global`
  without a `GLOBAL:*` epoch.
- **A body that cannot be scanned is refused (invariant 18).** Oversize is 413, a non-JSON body is
  415, and a tenant named at any depth of a JSON body is 403. It was skipped before.
- **Vectors only for live chunks (0016)** and **a halt when every live chunk vanishes**, both from
  the same review; see their migration and `core/hashing/delta.py`.
- `docs/status.html` moved to `ops/status.html`: `docs/` is the specification, and a hand-kept
  status snapshot is not.
