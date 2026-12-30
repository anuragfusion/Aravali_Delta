# ADR 0082: the class-question test asks "who writes this business in this state" with no carrier (2026-12-15)

> Merge note (2026-12-29): this record was ADR 0062 on the shubham line and is ADR 0082 on the merged line (docs/decisions/RENUMBERED.md).


Status: **built on branch `shubham`, 2026-12-15**, on the owner's "yes build the question set first" and
"yes go ahead with the $3 cap". Test tooling only: no rule of ingestion, enrichment, retrieval or resolution
changes.

## Why

The owner asked the console "who writes bop of vehiclas in Texas" and the first list was led by guides that
name Texas, not by vehicle businesses. Step 1 of the plan (build the search text from the console's reading)
was measured on the search test and rejected (2026-12-15), and the measurement showed why the test could not
judge it: of its 512 text questions only 3 name a kind of business without naming a carrier. The search test
(`ops/retrieval_eval.py`) always sends the question's carrier; a producer asking which carriers write a
business does not have one.

## Decision

1. **A question** is what a producer types: a business in everyday words, a line when the seed has one, a
   state, and no carrier. One in four is typed casually (lower case, the line abbreviated, at most one
   small slip). Code refuses a question that does not name its state or names a carrier.
2. **A seed** is one confirmed verdict fact (ADR 0080, `ops/eval_verdicts_<split>.jsonl`), so the business
   is printed in a guide. Its own row is first found by the real search (its carrier, every state, the
   chunks of guides naming no states); a seed whose row is not found is skipped. A guide naming no states
   gets a state from a fixed rotation (TX, CA, NY, FL, IL, OH, PA, GA, NC, MI, AZ, WA); a guide naming states
   gets one of its own, never an excluded one. Carriers are taken in turn, one question per printed name.
3. **The answer set** is every printed class name, of any carrier, that is the same business: code
   shortlists the 30 names nearest the seed (local bge-m3), and two judges (Qwen3-VL, Nova Pro) each mark
   the ones a producer asking this question would want answered; a name counts only when both mark it. The
   seed's name always counts. The drafter is Kimi K2.5; Haiku is not used anywhere, because the console's
   class step is Haiku and the test must not be written by what it tests. Each answer's carriers are
   checked findable for the question's state (that carrier, that state and the guides naming none); a
   question with no findable answer is dropped. Sealed facts' names enter the sealed questions' pool only.
4. **Splits** follow the seed's (ADR 0080's carrier splits). One question per business in a split; a
   validation or sealed question sharing ANY answer name with a development question is dropped, so a
   change tuned on one business cannot reach the held-back sets through another carrier's name for it.
5. **Scoring** (`ops/class_eval.py`): the question as typed, its state, no carrier, k = 10, with the chunks
   of guides naming no states apart (ADR 0072), as the console sends it. A hit is a chunk of a carrier that
   prints an answer name, holding the name whole and not excluded for the state. Reported: recall at 1 and
   5 in the state's matches (`main`, the list a person sees first) and in the guides naming none (`apart`),
   in the top 5 of either, and the share of findable answer carriers seen. Broad questions (more than 8
   answer names) and casual ones are also reported apart. Sealed is totals only.
6. **A person's word wins**: `decisions.jsonl` in the working directory drops a question or removes answer
   names before the files are written (`approve --decisions`).

## Built

`ops/class_questions.py` (prompts, code checks, dedupe, hit rule), `ops/class_pool.py` (printed names and
their carriers, embeddings, shortlist), `ops/draft_class_questions.py` (plan, draft, judge, approve; each
resumable, one spend ledger), `ops/class_eval.py`, `tests/unit/test_class_questions.py` (8). Questions:
`ops/eval_class_questions_{development 150, validation 51, sealed 25}.jsonl`. Working data:
`aravali-console/review/class_questions/`. Spend $0.32 of the $3 cap (drafting $0.03, judging $0.29).

Of 332 facts tried, 324 had their row found; 323 questions passed the code checks. Three were dropped by
decision: one because the drafter wrote the empty line marker into it (the listing now says to name no
line), and two by the owner on 2026-12-15 ("Wood frame", a construction type the question turned into
renovation contractors; "Service", too vague for an answer set). The next questions in line took their
places, one of them asking by a printed class code ("72311").
Answer sets: median 2 names in development (83 of 199 only the seed), up to 25 for broad seeds
("Manufacturing", "Retail", "Hospitality"). Validation lost 39 of 90 to the development overlap rule.

## Baseline (dev database, chunker c16, enrichment e7, 2026-12-15)

| split | n | main@1 | main@5 | apart@1 | apart@5 | either@5 | carriers seen |
|---|---|---|---|---|---|---|---|
| development | 150 | 17.3 | 24.7 | 38.7 | 51.3 | 62.7 | 58.4 |
| development, broad | 8 | 50.0 | 62.5 | 37.5 | 50.0 | 75.0 | 41.9 |
| validation | 51 | 11.8 | 11.8 | 51.0 | 74.5 | 74.5 | 68.4 |
| sealed | 25 | 0.0 | 4.0 | 64.0 | 88.0 | 92.0 | 98.0 |

Repeated: identical. The list a person sees first holds a right answer in its top 5 for one question in
four (development) and almost never in the held-back splits, while the guides naming no states hold one in
half to nine in ten: the owner's observation, measured.

## Limits

- Builder-run and model-judged: the answer sets are two models' agreement, not a person's; a person can
  overrule them (decision 6). Seeds come from the facts' carriers, so development leans on ten carriers.
- A carrier whose row for the business applies only to other states is not findable and not counted.
- Most development seeds come from guides that print no line (21 of 150 questions name one).
