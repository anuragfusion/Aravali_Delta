# ADR 0056: P7, deleting the pattern code (plan; no code changes; owner approval needed per step)

Date: 2026-12-16. Status: plan. Nothing here is deleted. Each step needs the owner's approval.

## Why P7 cannot start yet

The reader runs only on a SILENT document: one where the pattern path wrote no appetite row
(`gate_open`, `core/enrichment/reader_ingest.py`, ADR 0052). 31 pattern documents (20 Hartford state
guides, 6 Chubb, 2 AmTrust, biBERK, CNA, Travelers) still get their rows only from the pattern path, and
the P5 parity report switched none of them on. The gate itself reads the pattern path's output, so
deleting the matrix code would make every document silent: that IS the switch and must be done on purpose,
document by document, not as a side effect of a deletion.

## What was measured (import tracing only; no coverage run, no document replay)

Method: AST import graph over `core`, `api`, `worker`, `ops` and `tests`. It cannot prove a module is dead
by itself; step 1 below does that.

### Remove (high confidence)

| What | Lines | Why |
|---|---|---|
| `core/chunking/matrix.py` | 355 | Only `core/chunking/document.py` imports it (`build_matrix`) |
| `core/chunking/rows.py` | 118 | Only `matrix.py` imports it |
| `core/chunking/segments.py` | 84 | Only `matrix.py` imports it |
| Carrier-keyed tables in `core/enrichment/wording.py` (`LEVELS`, `LOBS`, `column_key`, the Chubb "+" modifier) | part of 108 | The reader never reads them (ADR 0054) |
| Carrier rows in `seeds/level_words.csv` | 19 rows | Carrier-keyed level words |
| `core/enrichment/legend_scope.py` | 89 | No production importer; one test |

### Remove after checking (medium confidence)

`core/chunking/class_list.py` (200, golden Hartford class-list test), `checks.py` (203), `legend.py` and
`statements.py` (144 + 67; `vision.py` also imports `statements.py`), `document.py` (195, may shrink and not
go; 16 tests), `core/enrichment/appetite_rows.py` (196; also imported by `ingest`, `re_enrich`, the database
layer and `ops/backfill_reader_entries.py`), `note_scope.py` (169), `carry_forward.py` (62; `ops/carry_forward.py`).

### Keep (never delete)

- `core/chunking/grid.py`, `cell_match.py`, `page_key.py`, `signature.py`, `label_beside.py`, `marks.py`:
  the reader's cell-placement path (ADR 0055). `grid.py` is not the old matrix code.
- `core/chunking/headers.py`: `grid.py` needs `match_rotated` and `rotated_runs`. Only matrix-only parts may go.
- `core/enrichment/grid_rows.py`, `sections_rows.py`, `confirmed_levels.py`, `reader_ingest.py`, `read_document.py`.
- The general enrichment tiers (`tier1_structural`, `tier2_dictionary`, `tier3_classifier`, `deterministic`,
  `run`, `jurisdictions`): jurisdiction, structure and classification from the spec, not appetite pattern code.
  An earlier plan note listed tier1 to tier3 for deletion; that was wrong and is withdrawn.
- `wording.py` and `level_words.py` as FILES: the reader imports `norm`, `UNKNOWN_CONFIDENCE`, `LOB_NAMES`
  and `BOTH_MARKS` from them. The generic helpers move to a neutral module first; only the carrier tables go.

## Steps, in order

| Step | What | Gate |
|---|---|---|
| 1. Inventory | Read-only: for each "remove" and "after checking" module, its importers, its tests, and the documents it still writes rows for. Prove dead code by coverage on the unit, integration and golden suites. | Owner approves the proven list. No file changes. |
| 2. Close the P5 gaps | Text-status tables, letter-mark keys, Hartford CO and GA text layers, the 80 Travelers classes, Chubb copy 6 and the Chubb portal guide; a repeatable `ops` parity report. | Parity report: no document loses classes or rows. |
| 3. Levels for the 31 | Owner confirms legend, line and heading entries for the 31 documents BEFORE the switch (one chance per document, ADR 0050 addendum). | Level comparison against the old rows, as far as it is possible. |
| 4. Switch | Change the gate so the reader runs on pattern documents; re-baseline each document under a new reader version, one at a time. | Per-document gate (net gain, no document drops), a prediction first, owner approval, pending ops 0. |
| 5. Shadow period | Run both paths for an agreed period with the pattern rows kept. | 0 differences left unexplained. |
| 6. Move helpers | Move `norm`, `UNKNOWN_CONFIDENCE`, `LOB_NAMES`, `BOTH_MARKS` out of `wording.py` to a neutral module. One concern per commit. | Full suite and `make lint` pass. |
| 7. Delete | Smallest first, one concern per commit: carrier tables and CSV rows; `rows.py`, `segments.py`, `matrix.py`; then the "after checking" modules the inventory proved dead. | After each commit: unit, integration, golden, isolation, `make lint`, coverage at or above the floor. |
| 8. Tests | A test that tests deleted code is retired only through a golden file plus an ADR; never deleted or weakened otherwise. | ADR written. |

## Constraints

- Invariant 3: the switch is a re-baseline under a NEW reader version; a single crawl never deletes a chunk.
- Never invent carrier appetite content for a fixture. Existing real-document fixtures stay.
- ADR 0055: new layout code only where the LLM reader plus verification cannot do the job.
- Ruling of 2026-12-09 ("`wording.py` leaves Python before Wave 2") is met only at step 7.
- No `if carrier ==` branch is added at any step.

## Open

- P8 (blind new-carrier test) is parked (Markel disallows automated fetch; the other candidate carriers are
  HTML pages and `html_enabled` is off). Deleting the pattern path removes the fallback, so a blind proof or an
  agreed replacement should come before step 7.
- Human confirmation per document is the main cost of step 3 and grows with each carrier.
