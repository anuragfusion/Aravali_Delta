# Evaluation

The probe set is a release gate, not an experiment. A phase is not done
because pytest passed.

## The probe set

50 questions with known answers, drawn from real documents. Half are held
back and never tuned against. Rebuild the held-back half only when the corpus
changes enough to invalidate it, and say so when you do.

It must include, as named cases:

- a carrier that writes a class in one state and declines it in a neighbour
- a question whose honest answer is "no appetite established"
- an SOP that overrides a carrier's published position
- a carrier-to-agency statement that contradicts the published guide
- a class stated in NAICS where the carrier's guide uses SIC
- a table row whose meaning depends on its header
- a question spanning five states where the answer differs across them

## Metrics

| Metric | Measures | Gate |
|---|---|---|
| Recall@5 | Is the right evidence retrieved at all | regression blocks release |
| Precision@5 | Is retrieved evidence relevant | regression blocks release |
| Citation accuracy | Does the cited chunk actually support the claim | any failure blocks |
| Abstention accuracy | Does it say "not established" when it should | any failure blocks |
| Unsupported-claim rate | Claims with no supporting chunk | any failure blocks |
| Isolation | Did unauthorised data ever appear | any failure blocks |
| p95 TTFT | Latency | budget in `06-retrieval.md` |

Abstention accuracy is the metric most worth protecting. A system that
answers everything scores well on recall and is useless, because a producer
cannot tell which answers to trust.

## Stage-level measurement

Measure ingestion, enrichment, retrieval, rerank and resolution separately.
An end-to-end number tells you something is wrong; it never tells you where.
Resolution in particular is pure code and can be measured exactly, with no
sampling and no judge.

## Definition of done — three gates

A phase is complete when all three pass. Not one, not two.

| Gate | Passes when |
|---|---|
| **Engineering** | Code, migrations, `make lint`, `make test`, coverage floor |
| **Architecture** | `/invariants` clean, the isolation suite green |
| **Domain** | Probe cases for this phase pass, and every new domain assumption is either sourced or listed in `docs/verify.md` |
