# ADR 0035: a table row with cells is not sent to the classifier

Status: owner-approved 2026-12-07. Tests first, built.

## Problem

On Chubb 23 chunks were quarantined `enrichment_failed: classifier`. Single-chunk calls showed why: for a
row with several columns Kimi returns one tag per column (all `id: 0`) and invents a polarity ("avoid")
that is not in the schema, so the whole reply is off-schema. Retrying does not help; it is the input.

Those chunks do not need the tags. A table row's appetite comes from its cells through the table read and
the ADR 0027 wording table, never from the classifier. The chunk-level polarity was `target` on 66 of 67
CNA chunks, and nothing reads it: `conditionality` is written in `core/db/repositories/ledger.py` and read
nowhere in `core/resolution`, `core/retrieval` or `api/` (grep, 2026-12-07). Only carrier appetite guides
are ingested today, so `document_kind` is also almost always `appetite`.

## Decision

1. `is_classifiable(chunk)` is False for `chunk_kind == "table_row"` with `cells`. Those chunks skip tier 3
   and keep `document_kind`, `conditionality` and classifier provenance empty. NULL is "not determined", never
   a value, and does not quarantine (`required.py` does not ask for them).
2. Prose, lists, table blocks, and a table row with no cells are classified as before.
3. `docs/05` tier 3 gains one line saying so. This narrows "polarity per row" to rows without a table read.

## Cost

Table rows lose chunk-level `document_kind` and `conditionality`. If retrieval ever filters on
`document_kind`, table rows will not match it; the row is in `docs/verify.md`. Conditionality that sits in a
table cell is carried by the cell's modifiers, not by this tag.

## Addendum 2026-12-07: tier 3 is off by default

A re-ingest of Travelers (60 pages) with table rows skipped still quarantined 10 prose chunks
(`classifier`): two-column "Let's get started" pages whose extracted text interleaves columns and holds
several Target/Avoid statements. Kimi returns one tag per statement, all `id: 0`, with the word "avoid",
which is not in the schema. Those chunks hold real appetite text and were absent from the live corpus
because of a tag nobody reads. The classify stage was also 465 s of a 577 s run.

Only carrier appetite guides are ingested, so `document_kind` carries no information, and `polarity` and
`conditionality` have no consumer (see above). So:

1. `classify_enabled` (Settings, default False). When off, `enrich_all` still runs tiers 1 and 2 and makes
   no model call; `document_kind`, polarity and `conditionality` stay empty and no chunk is quarantined for
   a classifier reason. The code is kept behind the flag, not deleted.
2. Turn it on when a non-appetite document type is ingested (rate, marketing, an agency SOP) or a filter or
   verdict starts reading `document_kind` or `conditionality`.
3. A prompt that works for dense prose was measured on the 10 chunks, single-row, 3 calls each: the
   current prompt 0 of 30 valid, a "return exactly N tags, one per row, polarity one of the five words, mixed
   means unspecified" prompt 30 of 30. Not measured in a 20-row batch. Kept here for the day the flag is on.
   Polarity of a mixed chunk is unreliable even then (7 of 10 chunks gave the same answer 3 times).
