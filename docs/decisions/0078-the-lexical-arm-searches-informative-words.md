# ADR 0078: the lexical arm searches the question's informative words (2026-12-14)

> Merge note (2026-12-29): this record was ADR 0058 on the shubham line and is ADR 0078 on the merged line (docs/decisions/RENUMBERED.md).


Status: **built on branch `shubham`, 2026-12-14**, after the owner's "continue" on the plan. Amends ADR
0023 (the lexical arm's query). docs/06 is unchanged: the lexical arm stays the RECALL arm, not the
ranking arm.

## Why

The search test's misses on development guides (369 questions, 12 guides) were diagnosed arm by arm.
For 31 answers that exist whole in a chunk but ranked below 5, the dense arm found 30 of them (ranks
1 to 50) and the lexical arm found 2. `websearch_to_tsquery` asks for EVERY word of the question; a
natural question ("What is AmTrust's BOP appetite for floor covering stores?") rarely has all its words,
the carrier's name included, in the one chunk that answers it. On 120 development questions the lexical
arm returned nothing for 86 (72%) and five or more chunks for 9: search was dense-only in practice, and a
class name in a long class list got no help from its own words.

Asking for ANY word was measured and rejected: development Recall@5 84.8 / 82.5 -> 75.0 / 79.1, AmTrust
-34 points, The Hartford -48. `ts_rank_cd` does not weigh a word by how rare it is (it is not BM25), so the
carrier's name and the boilerplate of a long class list ("appetite", "BOP", "store") outranked the rare
words that decide ("floor", "covering").

## Decision

1. The lexical arm searches the question's informative words: its lexemes (`to_tsvector('english')`,
   as the chunks were indexed) held by at least one searched chunk and by no more than
   `lexical_common_share` (0.05) of them. A word held by one chunk is always informative: in a small scope
   5% of the chunks is less than one. Any informative word matches; `ts_rank_cd` still orders them, so a
   chunk holding more of them ranks first. No informative word: the lexical arm is empty, as today.
2. The share is counted over the one carrier asked for (its own boilerplate is what drowns its class
   names), else over the whole scope. Word counts come from `ts_stat` and are kept in the process for
   `lexical_stats_seconds` (600): reading them visits every chunk of the scope (about 80 ms for the
   whole dev GLOBAL scope). A count a few minutes old only moves a word across the share's line; the
   filters are inside the query and are never affected.
3. Only lexemes of plain letters and digits are written into the query (`to_tsquery('simple')`, joined
   by `|`); a number is a word (a class code is often the most informative one).
4. 0.05 was fixed before it was measured and was not tuned (docs/verify.md).

## Measured (dev database, 2026-12-14; guardrails of ops/eval_splits.json)

| Recall, carrier filter | Before | After |
|---|---|---|
| Development @5 (dev / held back) | 84.8 / 82.5 | **88.0 / 86.4** |
| Development @1 | 66.9 / 58.8 | 65.8 / 66.7 |
| Development @5, words in any order | 92.4 / 88.7 | 95.7 / 91.0 |
| Validation @5 (4 carriers, 47 model-reviewed questions) | 91.5 | **95.7** |
| Sealed @5 (7 carriers, 21 questions; totals only) | 95.2 | 95.2 |
| Sealed @1 | 76.2 | 66.7 |

- Paired, development: 19 questions gained, 6 lost (sign test p ~ 0.015). Validation: 3 gained, 1 lost.
- Per carrier: AmTrust +14, The Hartford +10, AXIS +6 (development); Penn National 4 -> 7 of 8
  (validation, a 76-page class list it was never developed on); no development carrier fell; QBE lost
  one question (rank 3 -> beyond 10: its rarer words pulled other QBE chunks up).
- Wrong-state results stay 0; the "no states" list's recall rose 81.7 / 80.5 -> 84.7 / 85.2.
- Sealed at rank 1 lost two of 21 questions (each still in the top 5): within noise at that size, but
  the wrong direction; watched at the next milestone.

## Limits

- One share for every scope; a better weight (true BM25 or a reranker) may do more. Not tried.
- The questions are small samples: one validation question is 2 points, one sealed question 5.
