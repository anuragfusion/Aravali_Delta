# ADR 0074: a model's reading of each page adds verified chunks beside the rule chunks (proposed)

> Merge note (2026-12-29): this record was ADR 0054 on the shubham line and is ADR 0074 on the merged line (docs/decisions/RENUMBERED.md).


Status: **superseded by ADR 0076 (2026-12-13)**: a model points at LiteParse runs instead of writing text, and no model sets states. Was: **proposed on branch `shubham`, 2026-12-12, for the owner and the repo owner. Not built.** If
accepted it amends ADR 0018 ("nothing from this path is written live without a person or a
deterministic agreement") for chunk text only, and the owner's ruling of 2026-12-11 that a model
reads a page only as a routed fallback. It changes nothing for appetite rows and statements: those
stay `needs_review` (ADR 0018, ADR 0038).

## Why

The answer-accuracy test (`ops/retrieval_eval.py`, 369 questions) at embedding generation e3 found that
the largest loss left is text read out of order, not text missing. With the carrier filter, the
answer's words sit in a top-5 chunk for 89.1% of the development questions, but in order for only
77.2%. The cause is layout: tables whose cells wrap onto a second line (AXIS "Recent Wins", AmTrust's
class tables), and grids or short lists in two or three columns read straight across (Arch p2,
Berkshire Hathaway wholesale property p2). The rules read every word (LiteParse); they cannot tell a
two-column list from a two-column table, which is the judgement a model makes well.

## Measured (scratch copies of the local corpus, chunker c14, enrichment e5, generation e3)

The repo's vision reader (`core/chunking/vision.py`) read each page through the gateway's `extract`
task (ops/litellm/config.yaml routes it to Kimi K2.5 on Bedrock, Claude Haiku 4.5 as fallback; the
spend records name the alias only, so which model answered each call is not recorded), text and image,
twice. A string was kept only if both reads produced it and `PageText.support` found it on the page;
marks (a legend's key or meaning, or a short value repeated down a column) were dropped. Each table row
became one chunk (column header line and row), each list one chunk.

| Recall@5 unless named | Dev | Held back | Recall@1 dev | Recall@1 held back | State + unstated, dev / held back |
|---|---|---|---|---|---|
| e3, today | 77.2% | 78.5% | 60.3% | 52.0% | 75.0% / 77.4% |
| 15 pages chosen from dev misses, chunks added | 86.4% | 83.0% | 64.7% | 54.8% | 81.5% / 81.4% |
| The same 15 pages, old prose chunks removed | 77.2% | 74.0% | 60.9% | 52.0% | 71.7% / 72.3% |
| **Every page, chunks added** | **89.1%** | **84.2%** | **66.8%** | **58.8%** | **83.7% / 81.9%** |

Every page: 686 calls (30 reused from the 15-page run), $3.42 in total, about $0.004 a call; 30 calls
(4%) were off-schema and rejected; 60 pages with under 20 words were not read; 317 pages had two
readings; 3,631 chunks were added beside the 4,412 live ones. 8,129 cell values were dropped (marks, not
agreed, or not on the page), with 211 row labels and 355 list items. With the carrier filter, 22
development and 11 held-back questions moved into the top 5; none and 1 moved out (rank 5 to 7, crowded).

The questions cover about a dozen documents and were written by the builder from the pages, not by
producers; the Phase E probe is still to come (docs/verify.md).

## Proposal

1. **Every page of a GLOBAL PDF with at least 20 words is read twice** at ingest, by the `extract` task,
   text and image. The reading is cached by page bytes hash, model alias and prompt version, so a page
   is read again only when one of those changes. Tenant documents are out of scope (invariant 16, and
   the provider's data terms are unverified).
2. **What is kept.** A row label, cell value, list item or heading only if both reads produce it
   (normalised), **under the same parent** (a cell value under the same row label or group, a list item
   under the same heading or section, a row label under the same group; table titles are ignored, as
   `vision_compare` ignores them, because two reads word them differently), and the page's own words
   support it (ADR 0018's check, whole words, in order within 40 words). Marks are never kept: a mark's
   reading cannot be proved (ADR 0018 unchanged).
3. **Chunk text is the page's words.** Each kept string is replaced by the LiteParse words that support
   it, never the model's spelling. The trial used the verified model strings; this must change before
   anything is live.
4. **Added, never replacing.** A table row is one chunk: its group, label and kept cells, with the
   column-header line only when the cells line up one to one with the columns (below); a list is one
   chunk, split under 350 tokens. Removing the rule chunks measured worse: the reader returns tables and
   lists, not paragraphs. The rule chunks stay as they are; the model's chunks sit beside them.
5. **Enriched like any chunk.** Jurisdiction, lines and classes come from the chunk's own text through
   the normal enrichment (invariant 2: unknown stays empty). The trial copied the page's first chunk's
   scope onto its new chunks; production must not.
6. **Marked as a reading.** The display path starts "Model reading p{n}", and provenance names the
   reader version (prompt version and model alias), so a citation says where the structure came from.
   Every chunk still carries source, page and document version (invariant 11).
7. **A failed or disagreeing read costs nothing.** The page keeps its rule chunks only, as today; a
   failed call is retried on the enrich-retry schedule.

## The risk this accepts

Code proves that each string is printed on the page. It cannot prove the **grouping**: which item a
model put under which row or heading. A wrong grouping is a misattribution, such as a class placed under
the wrong line of business. That is the one thing ADR 0018 keeps a person for. Bounds proposed:

- both reads must give the same parent for a kept string (decision 2). Measured on the same readings
  (no new model calls): 3,617 chunks instead of 3,631, and **no cost** with the carrier filter: Recall@5
  89.1% / 84.2%, Recall@10 92.9% / 88.7%, the same questions found; Recall@1 66.8% to 67.4% (development).
  A first attempt that also required the same table title rejected rows both reads agreed on (Recall@5
  85.3% / 83.6%); titles are therefore ignored. It guards against one read misplacing an item; like
  ADR 0018's comparison, it cannot catch both reads misplacing it the same way;
- a person reviews a sample of each carrier's model chunks before its first release. A first sample
  check, by Claude against the rendered pages and not by a person (2026-12-12): 24 chunks drawn one per
  carrier and kind from the 3,617, 19 compared with the page, 17 grouped correctly (two-column lists
  among them, which the rules read across) and 2 misleading. Both were tables whose columns are not
  rows: IAT's "Undesirable Classes" (four independent column lists, paired across a line), and QBE's
  appetite grid (one unlabelled target-to-restricted scale across four columns; the values shifted
  against the header, so "Casinos" read as restricted). A column-header line is therefore printed only
  when a row's values line up one to one with the columns. Also seen: a row's cells lost when the model
  merged them (Intact's marine package), and declines lost with the marks (EMC's crosses), which the rule
  chunks keep;
- the rule chunk stays beside it, so the page's own order is always there for the answering model.

## Open

1. A new model or prompt version changes the structure of every page. Whether that is a parser version
   for invariant 3 (an explicit re-baseline of unchanged bytes) or needs its own rule.
2. Ingest time: two calls per page, 10 to 30 seconds each, read with bounded concurrency in the worker.
3. Gateway reliability: Bedrock image calls have failed in bursts before (ADR 0038, docs/verify.md).
4. Whether, later, a model chunk may replace the rule text for the region it covers (needs region
   mapping; not proposed).

## Rejected, or not now

- **Replacing the rule chunks.** Measured worse (above).
- **Routing only some pages.** The 15 hand-picked pages gained less than every page, and no signal in
  the rules finds them without the test's answers. A full read of this corpus costs about $3.40.
- **The model's text as chunk text.** Invented text where there is none today, and hashes that move with
  every model change (owner ruling 2026-12-11 stands).
- **A cross-encoder reranker.** ADR 0073: one to two points, a new service.

On acceptance, ADR 0018 gets a pointer to this one and PLAN.md a phase.
