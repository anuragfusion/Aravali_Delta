# ADR 0072: chunks from a guide that names no states come back, apart and unconfirmed (2026-12-11)

> Merge note (2026-12-29): this record was ADR 0052 on the shubham line and is ADR 0072 on the merged line (docs/decisions/RENUMBERED.md).

> Not merged (2026-12-30), decisions 1 to 4: `unstated_chunks` is left out of the merged line. ADR 0059's
> `unconfirmed_chunks` is the one list for text whose territory is not established (draft ADR 0059 amendment,
> decision 1). Decision 5 is not merged either: a standalone "Available in all 50 states" line would add
> territory, which that amendment's decision 3 rules out until the reader's territory is in Aravali. The code
> this record describes is on the shubham line only.


Status: **accepted on branch `shubham`, 2026-12-11 (owner ruling the same day); final when merged to
main.** Amends ADR 0033 decision 6 and nothing else in it. Invariant 2 is unchanged.

## Why

The answer-accuracy test (`ops/retrieval_eval.py`, 361 questions written from known facts) measured what
an agent gets today. With the carrier filter alone, the right text is in the top 5 for about two thirds
of the questions (chunker c14). With one state added, as `/v1/retrieve` always sends, it is there for
8% of the development questions and 5% of the held-back ones, and 206 of 361 questions get no chunk at
all. Of the corpus's 882 live prose chunks, 719 come from text that names no state and 91 say coverage
varies by state; 72 name states. The guides are not wrong to be silent: most appetite guides never say
where they are sold.

ADR 0033 already decided what a guide naming no states is worth: its row gives a verdict, qualified
`*_unconfirmed` with `jurisdiction_reason: guide_names_no_states`, used only when no state-confirmed
statement speaks, and only where "all states" reaches (states and DC, never territories). Its decision
6 kept prose out: "no chunk is returned for an unknown scope; the state filter is unchanged". That
leaves the producer with a qualified verdict whose evidence text is withheld, and with nothing at all
where the guide is prose.

## Decision

1. **A state request also returns the requested carriers' chunks whose jurisdiction is unstated**
   (`jurisdiction_mode` `unknown` or `varies_unspecified`), in their own list, `unstated_chunks`, never
   in `chunks`. Same query, same carrier and class filters, same scopes and row-level security, same k.
   `chunks` keeps exactly today's meaning: a state the request named.
2. **They are never a match.** The jurisdiction filter is unchanged: an unstated chunk can never satisfy
   it (invariants 2 and 17). Resolution never reads `unstated_chunks`; no verdict, gap or citation is
   built from them. Each one says, by being in that list, "this guide does not state where it applies:
   not confirmed for the state asked". The wording shown to a producer is the caller's.
3. **Only where "all states" reaches**, as ADR 0033's amendment rules: when every requested
   jurisdiction is a state or DC. A request naming a territory gets no unstated chunks.
4. **A request without states is unchanged**: it already searches every chunk, and `unstated_chunks`
   is empty.
5. **A territory a guide states for itself is read as stated** (parser plan C1, part 1): a line of the
   guide's own text that says, unhedged and standing alone, that it is available in all states ("Available
   in all 50 states", IAT) gives that territory to every chunk of the guide, as a state named in its title
   already does. Two look-alikes are not it, measured on the corpus: a licence ("licensed in all 50
   states and the District of Columbia", AXIS) says where the carrier may write, not where this guide's
   appetite applies; and one class's or line's value ("Lite MFG and Product driven risks: All states")
   speaks for that class only. The existing hedge rule stands: "may not be available in all states" is no
   statement of coverage. Listed in `docs/verify.md`.

## Consequences

- `docs/03-api.md` gains `unstated_chunks` beside `chunks`; `docs/06-retrieval.md` describes the second
  search. One more query per state request, at the same k.
- A consumer that reads only `chunks` sees no change.
- The isolation property holds by construction: the second search runs through the same scoped,
  row-level-secured path as the first, with the same filters but the state.

## Rejected

- **Count an unstated chunk as a match.** That is reading an unknown scope as every scope, which
  invariant 2 forbids.
- **Leave prose out (ADR 0033 decision 6 as written).** Measured: state questions find their answer
  for 5 to 8% of questions, against two thirds without the state.
- **Tag every silent guide as national.** A guessed territory that surfaces as an answer is the worst
  output this system has (CLAUDE.md §8).
