# ADR 0036: a table's Segment column is read, and a qualifier label keeps its segment

Status: owner-approved 2026-12-07 (option B). Tests first, built.

## Problem

Chubb Access's page 2 has two label columns: a bold Segment, centred on its group, and Business Type.
Only Business Type was read. "Oil and Gas | except Pipeline Operations" and "Mining | except Coal & Gold
Dredging" therefore became rows labelled "except Pipeline Operations" and "except Coal & Gold Dredging":
the chunk text never said Oil and Gas or Mining (18 appetite rows, 2 labels). `Row.section` was empty for
every row because `_sections` only takes headings within 12 pt left of the labels; Chubb's sit 74 pt away.

## Decision

1. `core/chunking/segments.py`: the boundary between groups is a horizontal rule that ENDS left of the
   row labels (Chubb: x 40 to 108, labels at 114), within the rows' own extent. A bold, unrotated name
   between two rules is that group's segment; a name on two lines is read top to bottom. The midpoint
   between two names is never used: groups of 2 and 4 rows put it on a row.
2. Not a grouping when fewer than two bands are named, when a rule runs on into the labels, or when the
   table already has headings of its own (`_sections` wins; nothing is overwritten).
3. The segment reaches every statement's text (`caption - section - label - column`), so a lexical search
   for "oil and gas" finds the row. `stable_path`, `slot_key` and `chunk_kind` are unchanged.
4. Option B for the class: a label whose first word is `except` or `excluding` is read with its segment
   ("Oil and Gas except Pipeline Operations"), and that is the row's `class_label`. Any other label is
   unchanged. Option C (every label prefixed) was rejected for now: it changes every Chubb class name and
   opens the question of how the caller's class names are matched.

## Evidence

Chubb Access Small Business Appetite Guide 2026, page 2, rendered: Segment "Oil and Gas", Business Type
"except Pipeline Operations". Columns: `appetite_rows.class_label`. Code: `statements._row_label`. Tests:
`tests/unit/test_segments.py`, `tests/golden/test_chubb_segments.py`.

## Result

Chubb 2026 page 2: 33 rows, 12 segments, every row has one. Golden `chubb.json` (the 2024 guide): 18 of 594
statements changed, the label only; every other carrier's golden is unchanged. All Chubb `table_row`
chunks change text, so a re-ingest supersedes them (same slots).

## Not decided

That a leading `except`/`excluding` qualifies the segment is read from this one page. Other carriers may
use it differently (docs/verify.md).
