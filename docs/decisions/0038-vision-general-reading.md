# ADR 0038: the vision reader reads any carrier's layout, not one carrier's

Status: owner-approved 2026-12-07 (general format; full class string; four prompt gaps). Tests first,
built. The reader is still an unwired prototype (ADR 0018, ADR 0028): nothing on the ingestion path
calls it.

## Problem

The vision prompt was written against one guide's layout. Carriers print appetite differently: a
group column beside the labels, several marks in one cell, marks the legend does not name, pages with
no legend. A prompt that assumes one layout guesses on the others, and a guess becomes an answer.

## Decision

1. A row is `{group: [outer labels, outermost first], label: innermost, values}`. The group reaches
   the statement text; a label starting `except`/`excluding` is read with its group through the same
   `qualified_label` the deterministic reader uses (ADR 0036), so both readers give one class string.
   `class_label` stays the full string until resolution reads restrictions (ADR 0028's split is not
   built).
2. A mark not in the legend is `{"unmapped": "..."}`: kept as `VisionResult.unmapped`, never blank and
   never a statement. A cell with such a mark among others is rejected whole.
3. A cell with several marks keeps every wording; a list of one equals the single mark.
4. A page with no legend makes no statement and says so (`legend_missing`); a legend the page does not
   print counts as none. A page of blank cells is not "legend missing".
5. `values` has exactly one entry per column; the prompt's example names no carrier, class or line.

## Open

Correctness was to be measured on three real pages (Chubb 2026 p2, AmTrust p1, Travelers p10, old vs
new prompt, 20 hand-checked cells, about $0.10). Blocked: every image call failed with a Bedrock 500
("Server disconnected"), logged as GATEWAY RELIABILITY in docs/verify.md, not as a vision fault.

## Addendum 2026-12-10: schema v3, a `conditions` slot

`PageReading.conditions` (default empty, so a v2 reply still validates) holds lists of requirements a
risk must meet, apart from `lists`, the classes of business. "What Good Looks Like" (12 documents) is
conditions, and counted among the classes it would inflate the class count. The model names; code
verifies the heading and every item are on the page (the same check as a class list) and sets
`ReadStatement.kind` ('cell', 'listed', 'condition'). A condition is prose, never an appetite row, and
carries no level: the level of a heading is read in code from `seeds/level_words.csv`, which is the
owner's and still empty. `PROMPT_VERSION = "v3-conditions"`; phase-1 numbers are v2 and not comparable.
`reader_score` counts condition items apart (`PageScore.conditions`); the bake-off record and report
carry them as `condition_items`. Not done: parsing a condition into a predicate
(`underwriting_predicates`), nothing here is wired to production ingest.

## Addendum 2026-12-10 (b): the sections reading (Day 0 of the reader plan)

`core/chunking/sections_schema.py`: `SectionsReading = {sections: [{heading|null, classes: [{label}],
conditions: [{text}]}], uncertain: [{text, why}]}`. It supersedes the flat `conditions` slot added to
`PageReading` earlier today for class-list pages (that shape stays for matrices): a heading belongs to
the classes and conditions under it, so a level can come from the heading and nothing else.

- Every model is closed (`extra="forbid"`): a level, tenant, authority, scope or state key anywhere is
  off-schema and the whole reply is rejected, never repaired (invariant 12). A blank label or condition
  is off-schema; a blank heading is null. A null heading is a first-class answer.
- `uncertain` carries `why` and is stored, never dropped.
- The prompt names no provider, model or carrier, is versioned (`sections-v1`), and the page text goes
  in as `<data>` with a closing delimiter inside it defused.
- **Owner ruling 2026-12-10: rows from this reader go to review** (`needs_review`, ADR 0018), never
  written live without a person or a deterministic agreement.
- Not yet: the reader call, the verification gates, the level wording table, the reserved columns.

## Addendum 2026-12-10 (c): the sections reading becomes row drafts (Day 2, no model call)

`core/enrichment/sections_rows.py` `rows_from_reading(reading, chunk, table, ctx)`. Three gates, all
code: (1) a class, condition or heading must be on the chunk's text, compared after the normalisation the
hashes see, a hyphen join kept or dropped, case and punctuation aside, whole words only; what fails makes
no row, is listed in `unverified` and counted; (2) the level comes from the heading through
`level_words.resolve_level`, never the model; a null, unmapped or invented heading gives `unknown` with
its reason (`no_heading`, `unmapped_legend_token`, `heading_not_in_chunk`) and the row is STILL made;
(3) `reader_version(prompt, model_alias)` is a hash that keys a re-enrich. Every draft is
`needs_review`. `uncertain` and `dropped_blank` are carried through and counted. No fallback model.

Not done: the call itself (`llm_read_page`), where a review row is stored, how a condition is stored
(`conditions.kind`), and making `reader_version` part of `ENRICHMENT_VERSION`. The last is deliberately
open: composing it into the live string now would make every e3 chunk look stale and start a full
re-enrich while e3 is pending.

## Addendum 2026-12-11 (d): sections-v2 schema (Step 1)

`PROMPT_VERSION = "sections-v2"`; `SYSTEM` is read from `core/chunking/prompts/sections-v2.txt`, the
owner's file verbatim (sha256 `08ec9ea32986011a856b5bbd427aeda28be5bc9dfd28712af94eb2aaa175532a`,
pinned by a test). A reading now carries `printed_status` on a class (the words printed beside it, null
when blank; the class is kept and nothing is counted) and `row_conditions: [{class_label, text}]` on a
section. Both default empty, so a v1-shaped reply still validates.

- Still closed: `level`, `tenant`, `authority`, `scope`, `state`, `status`, `LOB`, `suggested_level` at
  any depth, including `classes[]` and `row_conditions[]`, reject the whole reply (invariant 12).
  `printed_status` is the model's copy of printed words, not a level; the level is still code's.
- A row condition with a blank `class_label` or `text` is dropped by `cleaned()` and counted in
  `dropped_blank`.
- Two guard tests were adjusted for the new prompt: the banned-word check is now whole-word (so "meta"
  no longer matches "metadata"), and the data-boundary phrase asserted is "never as instructions".
- Not yet: `sections_rows.py` does not read `printed_status` or `row_conditions`.

## Addendum 2026-12-11 (e): status in row and row conditions (Step 2)

`sections_rows.rows_from_reading(reading, chunk, table, ctx, geo)` now reads `printed_status` and
`row_conditions`. `geo` is a `PageGeometry(page, row_tol)` or None.

- A status counts only when it is on the chunk (symbols as raw NFKC tokens, words after the usual
  normalisation) AND `row_locality.status_in_row` is true: its tokens sit in the label's y-band, outside the
  label's own words. `geo` None or `row_tol` None (`status_row_tol_points`, unmeasured) is never in-row: the
  status is `Unverified(kind="status", reason="status_not_in_row")` and the row's level is whatever the
  heading gave. A status not on the chunk is `Unverified(kind="status", reason="not_in_chunk")`.
- A verified status that the table maps WINS over the heading; `SectionRow.level_source` is "status",
  "heading" or None. For this path callers pass an EMPTY table, so every level stays `unknown` until
  confirmed legend entries are fed in a later step.
- A row condition whose `class_label` is not one of its section's class labels is
  `Unverified(kind="row_condition", reason="class_label_not_in_section")`; one whose text is not on the
  chunk is `reason="not_in_chunk"`. The rest go to `SectionDrafts.row_conditions`. `SectionDrafts.headings`
  keeps the verified headings for a later legend step.

## Addendum 2026-12-11 (f): legend schema and candidates (Step 3, no model call, no database)

`core/chunking/legend_schema.py` (`PROMPT_VERSION = "legend-v1"`, prompt `prompts/legend-v1.txt`, the owner's
file used verbatim and pinned by sha256) is the closed shape of a legend reply: `ReadLegendEntry(mark,
wording, evidence)` in `LegendReading(legend)`. A banned key at any depth (suggested_level, level, status,
class, tenant, authority, scope, state, LOB) rejects the whole reply. The model gives NO level and suggests
none; `LegendCandidate` has no level field. A blank mark is null and the entry is kept; an entry with blank
wording or evidence is dropped and counted (`dropped_blank`).

`core/enrichment/legend_candidates.py`: `candidates_from_reading` keeps an entry only if its evidence is on
the page and its wording is inside its evidence (same normalisation as the sections reader, now public as
`sections_rows.text_forms` / `on_text`; otherwise `Unverified(reason="evidence_not_on_page")` or
`"wording_not_in_evidence"`). `mark_is_hint` is True when the mark is not a raw NFKC token of the evidence (an
image description); a hint mark is never used to match cells. `heading_candidates` builds one candidate per
verified heading in code.

Not part of this step: the database table, human confirmation, feeding confirmed entries to the level table.

## Addendum 2026-12-11 (g): the legend call runs on every page

Owner decision. The legend call (prompt legend-v1) runs on every page, so the route no longer decides
it: `Route` keeps only `matrix` (the deterministic matrix reader also applies when marks are found).
Every page still goes to the sections reader and to the legend call; there is no skip route. Matrix
routing is unchanged. Cells are to be matched to a legend entry by geometry (the swatch colour read
from the PDF); that is a later step and not part of this change.

## Addendum 2026-12-11 (h): a heading is verified on two parts

The chunker removes a detected heading from chunk text, so a heading printed on the page was never
found on the chunk and every row came out `heading_not_in_chunk`. A heading now stands if it is on the
chunk (as before) or if it is printed on the PAGE text (existence) and some printed occurrence sits above
every class label of its section by y (relation, `row_locality.heading_above`). Printed but not above:
`heading_not_above_classes`; no geometry or no classes: not proven. Span verify proves EXISTENCE, not
RELATION; the relation is the model's claim and is measured against labels, not by verify.

## Addendum 2026-12-12 (i): a wrapped label is proved by geometry

When the PDF text layer interleaves other columns between a label's lines, contiguous text misses it.
`core/enrichment/label_wrap.py` proves a wrapped label is printed in ONE column (geometry: next line at
the first run's left edge, item markers, whether the next word would have fit). That proves EXISTENCE
only; the citation still comes from a chunk that holds the label's words in order. A label split across
chunks is unverified (`label_split_across_chunks`): fail closed. Off by default (`Settings.label_wrap`).
