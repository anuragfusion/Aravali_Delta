# Ontology

## Graph, not taxonomy

A taxonomy assumes one tree. Insurance classification is not one tree: NAICS,
SIC, NCCI, ISO GL and state WC codes overlap, disagree, and change on
different schedules. Modelling it as a tree forces a choice of parent that is
wrong somewhere.

So: `concepts` and `concept_edges` in Postgres. Not Neo4j — the traversals are
two hops deep and the join cost is irrelevant next to the operational cost of
a second datastore with its own backup, access control and tenancy story.

## Bounds on expansion

- 2 hops maximum
- confidence floor 0.60
- `synonym_of` and `narrower_than` only
- `excludes` edges are **never** used to expand. An exclusion is a fact to
  surface, not a direction to search in.
- Expansion affects recall only. It never changes an appetite verdict, and an
  expanded match is labelled as such in the citation.

## Auto-ontology tooling

NVIDIA's auto-ontology work builds a semantic layer over a structured
database — it is good at turning a schema into queryable concepts. That makes
it a candidate for the **book-of-business** side later (a tenant's own policy
and loss data), not for the class ontology, which is a curation problem with
authoritative external sources, not an induction problem.

Before adopting it, one blocking question: what is its multi-tenancy model?
If the induced layer is global, it cannot see tenant data. That question has
to be answered before any integration work, not after.
