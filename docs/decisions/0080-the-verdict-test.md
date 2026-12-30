# ADR 0080: the verdict test scores appetite rows against facts printed in the guides (2026-12-14)

> Merge note (2026-12-29): this record was ADR 0060 on the shubham line and is ADR 0080 on the merged line (docs/decisions/RENUMBERED.md).


Status: **built on branch `shubham`, 2026-12-14**, on the owner's "go, cap at $8, include rule pages,
recommended models" and "yes, confirm the pairs and commit with the ADR". Test tooling only: no rule of
ingestion, enrichment, retrieval or resolution changes. docs/14 is unchanged; this adds a stage it did not
measure.

## Why

The search test (`ops/retrieval_eval.py`) asks whether the right TEXT reaches the answering model. Nothing
asked whether an appetite ROW is right: whether "this class, under this line, shows this appetite" in
`appetite_rows` matches the guide. That is what a verdict is built from, and it is what the console now
shows people for a class. Two ways of making rows exist: the rule path (written rows on 25 of the 106
guides) and the page reader on `anurag-dev` (4,878 rows verified on 41 silent guides, none written until a
person confirms the line codes). Neither had been scored on the same yardstick.

## Decision

1. **Truth is a fact as printed**: page, class, group (the printed group or segment it sits under), line,
   wording (the printed words that state the appetite: a legend wording a mark stands for, a word in the
   row, or a list heading), how it is shown (mark | word | heading), states. A level is never part of a
   fact: a wording's level is a person's confirmation (ADR 0070, 0054).
2. **How a fact is made** (`ops/verdict_truth.py`, `ops/review_verdicts.py`): a model that is not a page
   reader drafts facts from the page image (Kimi K2.5 through `bakeoff-kimi-k2-5`; the `anurag-dev`
   reader is Haiku, the rule path has no model). Code refuses a fact whose class or group is not in the
   page's text, or whose line or wording is not in the guide's text. Two other models (Qwen3-VL, Nova Pro)
   review the rest against the page image, and a fact is kept only when both keep it. Pages: every page of
   a silent guide, and the pages of the other guides where rule rows are. Facts follow the carrier splits
   (`ops/eval_splits.json`); the sealed split is reported as totals only.
3. **Scoring compares printed wording** (`ops/verdict_eval.py`). For each fact, the rows for its class on
   its page and line give one outcome: correct, wrong, differs, no_appetite_word, unknown (no wording),
   needs_line, line_unmatched, missing. The same words, or extra words without a negation, match.
   `wrong_rate` = wrong / (correct + wrong); `coverage` = (correct + wrong) / facts.
4. **Any other pair of wordings is judged once, by a person**, in `ops/eval_verdict_wording_pairs.jsonl`:
   same (correct), different (wrong), not_appetite (the row's wording is not an appetite word, such as a
   line name or a contact line: the row lost what the guide says). A pair nobody judged is `differs`, never
   wrong; the run writes the undecided pairs to `pairs_todo.jsonl`. The owner confirmed the first 18 pairs
   on 2026-12-14 (proposed by Claude): 3 same, 2 different, 13 not_appetite.
5. **A fact naming no line, against rows that differ by line, is `needs_line`**: "one appetite for every
   line" cannot be judged against a guide that prints one per line.
6. **Group kept**: whether the class's rows still carry the fact's printed group (rule rows keep it only
   in their evidence text). Reported apart from the outcome.
7. **Rows come from a rows file**: written rows through `fetch_rows_for_verdicts`
   (`ops/verdict_rows.py`, states collapsed); a branch's verified-but-unwritten rows through that branch's
   own exporter, with no model call.
8. **The model audit is a pointer, not a rate**: the two reviewers check a sample of rows against the
   page, but they misread dense grids (Penn National p31: every `anurag-dev` row was right; both reviewers
   read the BOP "NA" column as Auto). Its "wrong" list says where a person should look.

## Baseline (2026-12-14; 854 facts: development 582, validation 238, sealed 34; $5.20)

| Rows | Facts | Correct | Wrong | Lost the appetite word | Other line | Missing |
|---|---|---|---|---|---|---|
| `anurag-dev` reader, development silent | 420 | 80 | 0 | 43 | 10 | 238 |
| `anurag-dev` reader, validation silent | 210 | 108 | 0 | 0 | 72 | 30 |
| rule rows (c14), development | 162 | 134 | 0 | 0 | 28 | 0 |
| rule rows (c14), validation | 28 | 21 | 1 | 0 | 0 (2 needs_line) | 4 |

- Where either way answers, it is almost never wrong. The gap is coverage: the reader's rows for classes
  listed under a heading such as "PROHIBITED CLASSES" carry the section's line heading instead (43), and
  "N/A" cells give no row (69 of the 72 on Penn National).
- The one wrong rule row: Chubb, "Qualified - Each Risk Considered On its Merits" read as "Strong Appetite".
- c15 (ADR 0079) leaves every outcome as it was; facts whose rows keep the printed group: 9 -> 33 of 101.

The search test also gained an opt-in `open` mode (no carrier, no state: what a person gets with empty
filter boxes). On c14: original halves 69.0 / 74.0, new guides 45.7, validation 79.0, sealed 87.0 Recall@5,
against 90.8 / 87.0, 84.1, 91.2, 95.7 with the carrier filter.

## Consequences

- Truth is model-made and model-reviewed; no person has checked it beyond the wording pairs. Facts on very
  dense grids are fewer: reviewers rejected most of them, or failed on them.
- A level is still not scored. Once a person confirms a guide's legend, both a fact's wording and a row's
  wording resolve through the same confirmed table, so this test then scores verdicts with no change.
- Coverage depends on which classes the drafter listed (at most 8 per page), not on every class printed.
- New pairs from a new rows file wait in `pairs_todo.jsonl` for a person; until then they are `differs`.

## Corrections (2026-12-14, owner)

- Seven development facts took a sub-group printed inside a list ("EAR (Erection All Risk)", "CAR
  (Contractors All Risk)") as their wording. Corrected from the page: that sub-group is the fact's `group`,
  and its wording is the list heading printed over it, "TARGETED CLASSES".
- Eighteen development facts were dropped: their wording was an industry grouping with no appetite word
  printed for it ("Manufacturing/Products, including, but not limited to:", 16 facts on two AXIS guides) or
  a limit ("Maximum Property Values ...", 2). The page prints no appetite for them, so there is no fact.
- The owner judged seven more wording pairs (25 in all).
- Twenty-four more development facts on the same two AXIS guides were dropped for the same reason (owner,
  2026-12-14): their wording was a grouping or a marketing heading ("Hospitality (accommodation and food
  services)", "Mercantile", "Other Classes", "Recent wins"). Every remaining fact (812: development 540,
  validation 238, sealed 34) carries an appetite wording.

Two reader fixes on branch `reader-fixes` (from `anurag-dev`; ADR 0075 addendum A1, ADR 0073 addendum A2 on
that branch) were measured with this test: anurag-dev's reader 184 -> 280 facts right, wrong 0 -> 1.
