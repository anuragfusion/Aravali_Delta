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
