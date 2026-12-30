# ADR 0076: a model maps each page's structure by pointing at LiteParse's words; the chunks it yields sit beside today's (2026-12-13)

> Merge note (2026-12-29): this record was ADR 0056 on the shubham line and is ADR 0076 on the merged line (docs/decisions/RENUMBERED.md). Its code was left out of the merged line, superseded by the insight-ingestion plan; the record is kept as history.


Status: **accepted by the owner on branch `shubham`, 2026-12-13** ("yes to all, use the new structure
task, go"), behind `structure_reading_enabled` (off by default). It replaces the proposal of ADR 0074
and amends ADR 0018 and the owner's ruling of 2026-12-11 that a model reads a page only as a routed
fallback. Nothing here lets a model set scope, authority, tenant or state (invariant 12; ruling R1).

## Why

The rules read every word on a page (LiteParse, ADR 0015) but recognise structure only in the layouts
someone built a reader for: of 403 pages on the live carrier documents on 2026-12-13, 90 were read as
grids or class lists and 313 became paragraphs under the nearest heading. Grids read straight across,
side-by-side lists run together, and a header that is a scale (QBE's Target -> Restricted arrow) loses
its meaning. ADR 0074 measured that a model's reading added beside today's chunks lifts retrieval, but
its text was the model's own strings, checked by string match, and its grouping could not be checked.

## Measured (trial of 2026-12-13, scratch copies of the dev database, 369 questions)

A model was given each page's image and its LiteParse runs, numbered, and answered only in run ids.
Code checked every pointer (below). Recall@5, development / held back:

| Corpus | Carrier filter | Texas + unstated (ADR 0072) |
|---|---|---|
| Today (c14, e5, e3) | 77.2 / 78.5 | 75.0 / 77.4 |
| **Reading chunks added, structure only** | **83.7 / 85.3** | **84.2 / 85.3** |
| Added, the model's places setting states (best of two prompts) | 83.7 / 85.3 | 76.6 / 79.1 |
| Reading chunks replacing today's prose | 77.2 / 77.4 | 56.5 / 55.9 |

Recall@1 60.3 / 52.0 -> 64.1 / 57.6; Recall@10 79.9 / 82.5 -> 88.6 / 90.4. Seven of the plan's eight page
examples came out right (EMC's ticks and crosses, QBE's scale, IAT, Utica, Philadelphia, AMERISAFE);
Arch's two-column table was not kept. Smaller models (Claude Haiku 4.5, Qwen3-VL, Gemma 3 27B) were much
worse at the task; two reads by Kimi K2.5 placed only 36% of items alike, so the better-checked of two
reads is kept, not their intersection. Cost: about $0.007 a page a read. The questions were written by
the builder from about a dozen documents; the Phase E probe is still to come (docs/verify.md).

## Decision

1. **Every page of a GLOBAL PDF with 20 or more runs is read** (owner ruling R2), twice, through the
   gateway task `structure` (docs/10): Kimi K2.5, **no fallback model**, because a reader version names
   one model (`core/enrichment/reader_version.py`). Tenant documents are never read (R5, invariant 16).
   A web page is never read: it has no page to render (`derive_chunks` asks the reader for PDF bytes
   only; fixed 2026-12-14, found before web pages were first ingested on dev: the outline call would
   otherwise have been paid for and the render would have failed).
2. **The model points; it never writes text.** It receives the page image and the page's runs with ids
   (`core/parsing/page_index.py`) and answers in ids only (`core/parsing/structure_schema.py`). Every
   word of a reading chunk is a LiteParse run; the path, the " | " separators and a scale's "step k of n"
   are code's.
3. **Code keeps only what it can see on the page** (`core/parsing/structure_check.py`,
   `structure_tables.py`): ids exist and are used once; a text's runs flow (beside, or on a line below
   and under); content sits below its heading; a cell sits in its own column and rows do not overlap;
   a cell said to show a key entry has a mark drawn in it, and every cell of one entry shows the same
   drawing (owner ruling R3: marks are kept when this holds); a scale's end labels sit over its first
   and last columns. What fails is rejected, never repaired; its runs become plain text chunks, so no
   word leaves search. An outline read once per document gives the headings across pages; a page's
   own reading wins over the outline on its page. Neighbour checks flag, they do not delete.
4. **Added, never replacing.** Today's chunks stay as they are. A reading chunk's slot key starts
   `reading|`, its display path `Model reading p<n> ›`, its provenance names the reader version.
5. **No model sets a state** (ruling R1, "not yet"). A reading chunk does not run the text tagger: it
   takes its guide's own scope (a title naming states, or the guide's "Available in all 50 states"
   line, ADR 0072) and is otherwise `unknown` (invariant 2). Measured: the model takes state names from
   company and licensing notices and contact tables; code proves a name is printed, not what the
   sentence is about, and those tags made state search worse in every variant tried.
6. **The reader version is part of the parser version** (ruling R4): the chunker's version string
   carries it, with the reading chunks' format (`READING_FORMAT`), when reading is enabled, so a new model or prompt is an explicit re-baseline of unchanged
   bytes (invariant 3), never a silent change of what a page yields.
7. **Readings are cached** in `page_readings`, keyed by the page's numbered runs and marks plus the
   outline context it was read with, and by reader version. A page is read again only when one of those
   changes, so a re-crawl of unchanged bytes yields the same chunks, and the re-derivation path
   (`core/rederive.py`) uses cached readings only and calls no model.
8. **Live only after a person's check** (R2): one page per carrier, compared with the rendered page,
   before reading is enabled on any database other than a scratch copy or dev.
9. **A failed or refused read costs nothing**: the page keeps today's chunks; nothing is retried inside
   the run beyond the gateway's own retries.

## Measured after the build (dev database, 2026-12-13)

- Re-baselined with the reader (106 documents, 5,088 reading chunks, $5.01): Recall@5 carrier 77.2 / 78.5
  -> 81.5 / 81.9, Texas + unstated 75.0 / 77.4 -> 82.1 / 80.8.
- Two fresh reads with the trial's earlier prompt scored 81.5 / 83.0 and 81.0 / 81.9: the trial's own
  reads (83.7 / 85.3) were a good draw. Between two reads of the same prompt, 38 of the 369 questions
  change whether they are in the top 5. The current prompt is no worse than the earlier one.
- The production build trailed the trial build on the same readings by 1 to 2 points. Cause: a reading
  chunk's stable path ("Model reading › … › kind:first line") is what it is embedded and indexed under.
  With the heading path alone, as rule chunks have, Recall@5 is 84.8 / 82.5 carrier and 83.2 / 81.9
  Texas + unstated (reading-chunk format f2, decision 6: a format change is an explicit re-baseline).

## Consequences

- The carrier corpus about doubles (about 4,300 -> 9,200 chunks on the dev data); the answering model
  sees some text twice, once as a paragraph and once as a structured row.
- A changed page is re-read and may be grouped differently; more chunk slots change per source than
  today, so the 30% halt (invariant 3) is reached more often on a real change.
- Ingestion is slower: two calls per page at 10 to 30 seconds each, a few at a time, within the
  ingest job's budget.
- The rule reader stays the only source of appetite rows; reading chunks carry no cells.

## Rejected, or not now

- **The model's places as scope** (ADR 0075's input, plan ruling R1): measured worse; not now.
- **Both reads must agree**: one of eight examples right; it discards most good readings.
- **A smaller model**: measured much worse at pointing.
- **Replacing today's prose**: measured worse (as ADR 0074 found).
- **A boilerplate guard on places** (a sentence printed in three or more of a carrier's documents):
  irrelevant while no model sets states.

## Open

1. The person's check per carrier (decision 8) and the SME review.
2. Whether one read per page, at half the cost, holds the measured result.
