# ADR 0084: one set of records for every guide (2026-12-15)

> Merge note (2026-12-29): this record was ADR 0064 on the shubham line and is ADR 0084 on the merged line (docs/decisions/RENUMBERED.md).


Status: **accepted by the owner on branch `shubham`, 2026-12-16** (drafted on "yes draft the spec and
run the coverage report", 2026-12-15; ruled "go with your recommendations, start the Penn National
trial"). Changes no code by itself: each field's reader is its own measured trial. Every number below is from the coverage report of the same day (dev
database, chunker c16, enrichment e7; 110 live GLOBAL sources, 9,522 live chunks).

## Why

The owner's concern: as carriers are added, the corpus must not be "half in one structure, half in
another", or search and resolution favour whichever guides happen to be well read. The report shows it
already is:

- **Appetite facts** (appetite rows): 25 of 110 sources, from 3 of 21 carriers. Every other carrier can
  be found by search but never answered from. 17 sources from 7 carriers have a page the reader
  recognised as a grid or class list, or 20 or more table-row chunks, and no facts (1,995 chunks; Penn
  National's 80-page class grid alone is 1,135).
- **States**: every chunk is evaluated (a mode is set); 30 of 110 sources name a state.
- **Lines on chunks**: `vector_store.lob_codes` exists and is empty for every chunk. Only facts carry a
  line. A trial (2026-12-15, not built) found labels taken from headings incomplete in 6 of 20 checked.
- **Document kind and date**: `chunk_ledger.document_kind`, `effective_date` and `documents.effective_date`
  exist (docs/02) and are empty everywhere.
- **The same words twice**: 3,094 of the 5,088 chunks added by page reading (ADR 0074) restate words an
  ordinary chunk of the same guide also holds (8 of 8 sampled were genuine). 542 Chubb page-reading
  chunks carry icon glyphs where the marks were not read.
- **Headings**: 1,036 chunks end in a heading that names nothing ("Document", "Page", "Repeated page
  text", "Text not placed").
- **Tests**: 98 of the 103 non-sealed sources have an old-test question or a verdict fact; 5 (257
  chunks) have neither. The class questions (ADR 0082) are drawn from printed class names, so they lean
  towards guides with class lists.

This is not a missing hierarchy: the schema has most fields. It is fields that are never filled, filled
for some guides only, or filled twice.

## Decision (proposed)

1. **Every guide becomes the same three records**, however it is laid out. Guides differ in shape
   (class grid, class list, flyer, manual, one-pager) and each shape keeps its own reader; what is the
   same is what comes out.

   | Record | One per | Fields | Today |
   |---|---|---|---|
   | Guide profile | document version | carrier; document kind (`appetite`, `guideline`, `rate`, `marketing`, docs/02); lines it covers; territory it states (ADR 0072); date; page shapes (ADR 0048) | carrier and page shapes filled; the rest empty or applied to chunks only |
   | Passage (chunk) | chunk | citation (invariant 11); layout kind (`chunk_kind`); passage kind (new, closed list below); states; lines; section path; the chunk it restates, if any | citation, layout, states, path filled; lines empty; kind and restates do not exist |
   | Appetite fact | class x line x state | carrier, line, class as printed, state, appetite level (an owner-confirmed wording, ADR 0070/0054), bands, the printed words, page | the schema is complete (`appetite_rows`); coverage is the gap |

   Passage kinds (closed list): `overview`, `class_appetite`, `eligibility_rule`, `limit_capacity`,
   `submission_process`, `coverage_description`, `contact`, `other`. `content_kind` is not reused: it
   names SOP sharing kinds (docs/02).

2. **Every field is in exactly one of three states**: a value with its evidence; `not_stated` (the guide
   was read and says nothing); `not_evaluated` (nothing has read it yet). `not_stated` is an answer and
   is shown as one. `not_evaluated` is a gap the report counts. Neither is ever filled by assumption:
   invariant 2's rule for jurisdictions, applied to every field.

3. **A model reads, code checks.** A model may propose a value, within invariant 12. Code keeps it only if
   its words are found on the page it cites and the value is in a closed list (line codes, jurisdiction
   codes, passage kinds, confirmed appetite wordings). A value that fails is `not_stated` or goes to a
   person, never guessed.

4. **A label is for ranking and display until measured safe as a filter.** A filter on an incomplete
   label silently hides a chunk (the line trial). A label may become a filter only with a completeness
   rule, measured.

5. **Shapes are detected, never declared**, except `prose` (ADR 0048, unchanged).

6. **A word the system does not know goes to a person once.** An unmapped grid column, an unconfirmed
   appetite wording, an unknown passage kind: the person's answer is stored as data and reused for every
   guide after it, never written as code for one carrier. (This extends `core/enrichment/wording.py`'s
   column table and the wording pairs.)

7. **Read twice is linked, not stored twice.** A page-reading chunk that restates part of an ordinary
   chunk records which one. How search uses the link is a separate decision.

8. **The coverage report is the gate.** It runs on every ingest. A field's gate switches on when that
   field has a reader: from then on a new guide does not go live with that field `not_evaluated`.
   Until then the report counts it.

## Not decided here

How each field is produced. Each is its own measured trial with rules fixed first, in this proposed
order: (1) the report as an ops script and health view; (2) facts for the grids that have none,
Penn National first; (3) the guide profile (110 records, small enough for a person to confirm every
one); (4) passage kinds as a ranking signal, measured on the class questions and the old search test;
(5) the restates link. Migrations, re-reading existing guides and halts follow each trial's own ruling.

## Rejected

- **One model pass that writes every field, unchecked**: fast and consistent-looking, and every error
  becomes a confident wrong answer (invariants 7, 12).
- **A category forced on every chunk**: `not_stated` is more honest and costs nothing.
- **Records stored as JSON or YAML documents**: search, resolution and row-level security read columns.
- **Code per carrier for each new grid**: does not scale past a few carriers; decision 6 instead.
- **Rebuilding ingestion around three fixed levels**: guides do not share one layout. The records are
  fixed; the readers are not.
