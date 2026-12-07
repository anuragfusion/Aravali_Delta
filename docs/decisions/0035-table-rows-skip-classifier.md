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
