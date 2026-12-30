# ADR 0077: a licence is not appetite, and a bare "nationwide" is not coverage (2026-12-14)

> Merge note (2026-12-29): this record was ADR 0057 on the shubham line and is ADR 0077 on the merged line (docs/decisions/RENUMBERED.md).


Status: **accepted by the owner on branch `shubham`, 2026-12-14** ("yes do it", after the rulings below).
Enrichment version e6 (e7 on the merged line). Narrows the reading of "all states" and of listed states in
`core/enrichment/jurisdictions.py`; docs/05's modes are unchanged.

## The owner's rules (2026-12-14)

1. Only what the document states is known. A guide that states nothing about states says nothing, and
   nothing is assumed (invariant 2).
2. A state outside a guide's exclusion list is "not in the list", never included (a label, built later).
3. A licence is not appetite: "licensed in" / "admitted in" feeds the licence and placement check
   (invariant 13), never a chunk's states.

A limit or an appetite stated for one state says nothing about another: no flattening, no inference
between states.

## Why

The multi-state test (`ops/state_eval.py`, 1,322 searches over 369 questions; ground truth read from the
106 guides' own pages, `ops/eval_doc_states.jsonl`) found that 19.3% of dev searches and 25.9% of
held-back searches returned, among the top five matches, a chunk whose guide does not cover the asked
state and whose text does not name it. Two chunks did all of it, each matching all 51 states:

- AXIS: "... a Chicago, Illinois property and casualty insurer licensed in all 50 states and the District
  of Columbia." A licence statement, read as coverage everywhere.
- IAT: "Recent Success: Nationwide equipment hauler with multiple Out of Appetite: ..." A description of
  an insured, read as coverage everywhere.

## Decision

1. "licensed" and "admitted" are no longer availability words: a listed state in a licence-only clause
   is not an inclusion.
2. An "all states" phrase whose clause speaks of a licence and of no availability sets no states.
3. A bare "nationwide" (no "states") sets states only when its own clause has an availability word or an
   exception ("available nationwide", "nationwide except NY"): the word is also a carrier's name and an
   adjective for an insured.
4. "appetite" right after "out of" is not availability.
5. Unchanged: a hedged "all states" is `varies_unspecified`; a bare "All states except OR" (docs/05's own
   example) still expands; the guide-level "Available in all 50 states" line (ADR 0072) still gives the
   guide's territory.

## Measured (dev, 2026-12-14, after re-enriching all 106 guides under e6; no model call)

- 2 of 9,393 live chunks change (the two above); every other chunk keeps its states.
- Multi-state test: searches with a wrong-state chunk in the top 5: 19.3% / 25.9% -> 0 / 0 (dev /
  held back); answer found as a match 81.2 / 76.3 and in the "no states" list 81.7 / 80.5, unchanged;
  answers returned as a match for a state their guide does not name 1.5% / 0.8% -> 0.8% / 0.8%.
- Search test (`ops/retrieval_eval.py`), carrier + Texas with the "no states" list: Recall@1 57.6 / 49.7
  -> 66.9 / 60.5, Recall@5 83.2 / 81.9 -> 84.8 / 83.6; carrier only unchanged (84.8 / 82.5). The two
  chunks had taken first place in most AXIS and IAT Texas searches. "Where is AXIS licensed?" now
  finds its quote only in the "no states" list: a licence is not a Texas match.
- Rejected: removing the chunk-level "all states" reading altogether. Same result on this corpus, but it
  would drop docs/05's "All states except NY" and the owner's rule 1 (stated means known).

## Limits

- Measured on 106 guides from 17 carriers; the questions come from 12 of them.
- A coverage statement worded only with a licence word, or a bare "nationwide" that does mean coverage,
  is now read as unknown: shown apart, never a match. That is the fail-safe direction (invariant 2).
