# ADR 0083: a state request may rank the guides naming no states with its matches, every chunk labelled (2026-12-15)

> Merge note (2026-12-29): this record was ADR 0063 on the shubham line and is ADR 0083 on the merged line (docs/decisions/RENUMBERED.md).

> Not merged (2026-12-30): topic order is left out of the merged line, provisionally. As built it ranks
> text whose territory is not established inside `chunks`, which ADR 0059 decision 1 rules out; keeping it
> would mean restating it over `unconfirmed_chunks`. That is a separate ruling for the owner and Anurag
> (draft ADR 0059 amendment, "Not decided here"). The code this record describes is on the shubham line only.

> Ruled (2026-12-31, Shubham as track B owner): stays out. If it comes back, it is restated over
> `unconfirmed_chunks` when the search reply contract is agreed, with Anurag's agreement.


Status: **accepted by the owner on branch `shubham`, 2026-12-15** ("go with your recommendations, start
phase 1"; measured; "yes start phase 2"). Amends, under `order: "topic"` only, where ADR 0072 decision 1 and
ADR 0075 decision 1 put a chunk. Invariant 2 is unchanged: no chunk gains a state, and the state filter of
`order: "state"` (the default) is exactly as before.

## Why

The owner asked the console "who writes bop of vehiclas in Texas" and got guides naming Texas first, not
vehicle businesses. Measured on the class questions (ADR 0082): the list a person sees first held a right
answer in its top 5 for 24.7% of development questions and 11.8% of validation ones, while the guides
naming no states held one for 51.3% and 74.5%. Ranking inside the first list was not the fault (its top 5
and top 10 differed by one question): its pool was. Only 30 of 110 sources name any state, 3 name Texas,
so a state request's first list is the best of a few guides whatever the question is about. Building the
search text from the console's reading (step 1) moved the second list, never the first; rejected twice.

Merging the two lists in the caller cannot fix it: a fused score is made of ranks within one search, so
the best of three Texas guides scores like the best of a hundred national ones however far off topic.

## Decision

1. **`order: "topic"`** (request option, default `"state"`): when the request also gets the chunks of
   guides naming no states (every jurisdiction a state or DC, ADR 0072 decision 3), ONE search runs over
   the chunks a state request may show (core/db/repositories/search.py, reach `union`):
   - stated for an asked state (`stated`),
   - naming an asked state as an exception (`excluded`, ADR 0075),
   - of a blind mode, `unknown` or `varies_unspecified` (`unstated`, `not_in_exclusion_list`),

   ranked by the same fusion as any search, k results. `chunks` holds them; `unstated_chunks` is empty.
2. **A chunk stated for other states only is never in it** (owner's rule 4, 2026-12-14: no inference
   between states), nor one of a non-blind mode with no state (an `all_except` with a blocked expansion).
3. **The label is the meaning** (owner's ruling R1): `jurisdiction_match` is on every chunk, and a
   consumer of topic order must present `unstated` and `not_in_exclusion_list` as "not confirmed for this
   state" and `excluded` as the exception it is. Mixing them in one ranking is allowed because nothing is
   stored, filtered or resolved as the state: invariant 2 holds on every axis it governs.
4. **Unchanged**: resolution (it reads appetite rows, never this list; verdicts, gaps and citations are
   the same), a territory request (no chunks of guides naming none, in either order), a request with no
   state (it already searches every chunk), and every caller that does not send `order`.
5. **The cache key carries the order** (`CacheKeyInputs.order`, invariant 14): the same chunks in another
   order are another answer.

## Measured (dev database, chunker c16, enrichment e7; rules fixed before any result)

Two orderings were tried, nothing tuned: **A** relevance only; **B** relevance picks the top k, then the
chunks about the state first. Choose on development (class questions, top 5 of the list shown first, more
than 3 points over today), guard on the search test (carrier + Texas + both lists: no carrier falls by 2 or
more questions) and the state test (no wrong-state match), then validation once.

| | today | A | B |
|---|---|---|---|
| class questions, development, top 1 / top 5 (n 150) | 17.3 / 24.7 | **40.0 / 52.7** (+52 −10) | 30.7 / 52.7 |
| class questions, validation, top 1 / top 5 (n 51) | 11.8 / 11.8 | **51.0 / 76.5** (+33 −0) | not run |
| search test, development, R@5 (n 361 / 151) | 88.9 / 70.9 | 88.6 / 76.8 (IAT −1 / +9) | 88.9 / 76.8 |
| search test, validation, R@1 / R@5 (n 57) | 35.1 / 91.2 | 68.4 / 91.2 | not run |
| state test: wrong-state matches | 0 | 0 | 0 |
| chunks stated for other states only, returned | | 0 in 2,169 searches | 0 in 2,050 |

B tied A at top 5 and lost at top 1, so A is built. The cost: a person sees 10 chunks, not 10 and 10, and
the share of the right carriers anywhere in them fell from 58.4 to 50.0 (development) and 68.4 to 66.9
(validation). Asked for 20 in topic order, as the console now does, it is 60.8 and 76.3: above today's
two lists of 10. Built code re-run: the same numbers as the trial (class questions 52.7 / 76.5). The sealed questions were not read. 44 of the 150 development
questions have no right answer in either list's top 10: ranking and content, not this decision.

## Consequences

- `docs/03-api.md` gains `order`; `docs/06-retrieval.md` describes the one search. A topic-order request
  runs one search instead of two.
- `Probe.unstated` (a flag) became `Probe.reach` (`match | unstated | union`).
- The console sends `order: "topic"` with k 20 and shows one list with each chunk's label.
- The ops tests take `--order topic`; the state test reads a match from the label, the same in both orders.

## Rejected

- **Merge the two lists in the caller by score**: scores are ranks within each search (above).
- **B, the state's chunks first within the top k**: no better at top 5, worse at top 1, and its order
  depends on k.
- **A third list beside the two** (as ADR 0075 rejected `exception_chunks`): every consumer would adopt it
  before it helped, and the same chunks would travel twice.
- **Make topic order the default**: FBSPL reads `chunks` as "the state asked" (ADR 0072); it opts in.
