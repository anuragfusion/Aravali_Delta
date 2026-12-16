# ADR 0056: P7, deleting the pattern code (plan; no code changes; owner approval needed per step)

Date: 2026-12-16. Status: plan. Nothing here is deleted. Each step needs the owner's approval.

P7 is in the owner-approved reader plan (2026-12-13): "P6 switch + re-baseline every source → P7 delete
pattern code (each retired test needs a golden + ADR line)", so that any carrier is ingested with no
static or carrier code. Decisions inside that approval this ADR follows: `tier3_classifier.py` is deleted
in P7; ADR 0054 names `level_words.py` and `wording.py` for P7. The ruling of 2026-12-09 ("`wording.py`
leaves Python before Wave 2") is a separate, earlier deadline.

## Why P7 cannot start yet

The reader runs only on a SILENT document: one where the pattern path wrote no appetite row
(`gate_open`, `core/enrichment/reader_ingest.py`, ADR 0052). The gate reads the pattern path's own
output, so deleting the matrix code would make every document silent: that IS the switch and must be done
on purpose, document by document (P6), never as a side effect of a deletion.

## Inventory (read-only, 2026-12-16)

Appetite rows by extractor (every row in `appetite_rows`, retired or superseded chunks not filtered out):

| Source of rows | Rows | Sources |
|---|---|---|
| Pattern path | 53,060 | 37: Hartford 20, Chubb 9, Travelers 2, AmTrust 2, biBERK 1, CNA 3 |
| of which `class_list` (Hartford) | 31,758 | 20 |
| of which matrix and segments | 21,302 | 17 |
| Reader | 4,913 | 23 |

The P5 parity report counted 31 pattern documents; the row data shows 37 sources. The switch (step 4)
covers the 37.

Carrier names in code string literals (AST scan of `core`, `api`, `worker`, docstrings excluded): only in
`core/enrichment/wording.py`. No `if carrier ==` branch exists. The carrier NAME still drives logic in two
places: `appetite_rows.level_for` and `decline.legend_entries` both look up `wording.LEVELS[carrier]`.

## What goes

### Whole files (exact line counts)

| File | Lines | Why |
|---|---|---|
| `core/chunking/matrix.py` | 355 | Pattern matrix; only `document.py` imports it |
| `core/chunking/checks.py` | 203 | Matrix checks; only `document.py` |
| `core/chunking/class_list.py` | 200 | Built on 17 Hartford guides; `_SCOPE` and `_CLAIM` match the sentence "as The Hartford words it" (its own VERIFY) |
| `core/enrichment/appetite_rows.py` | 196 | The pattern row writer; uses `LEVELS`, `LOBS`, `column_key` |
| `core/enrichment/note_scope.py` | 169 | Used only by `appetite_rows.py`; uses `LOB_NAMES` |
| `core/chunking/legend.py` | 144 | Pattern legend (CNA "X" key line) |
| `core/enrichment/tier3_classifier.py` | 119 | Named for P7 in the 2026-12-13 approval |
| `core/chunking/rows.py` | 118 | Only `matrix.py` |
| `core/enrichment/legend_scope.py` | 89 | No production importer |
| `core/chunking/segments.py` | 84 | Chubb's segment column; only `matrix.py` |
| `core/chunking/statements.py` | 67 | Chubb page; also imported by `vision.py`, which must stop using it first |
| **Total** | **1,744** | |

### Parts of files (estimated by reading, not counted line by line)

| File | Size | About | What goes |
|---|---|---|---|
| `core/enrichment/wording.py` | 108 | 85, then the file | Carrier tables `LEVELS`, `LOBS`, `LOB_NAMES`, Chubb "+" modifier; the helpers move first |
| `core/chunking/document.py` | 195 | 100 | Matrix, class-list and legend parts of `analyse()` |
| `core/chunking/headers.py` | 111 | 25 | `horizontal_headers` and helpers; rotated-header code stays for `grid.py` |
| `core/enrichment/decline.py` | 39 | 15 | `legend_entries` (carrier-keyed); `can_express_decline` needs a replacement fed by confirmed legend entries |
| `core/enrichment/level_words.py` | 103 | up to 103 | Deleted after its generic part moves (see below) |
| **Total** | | **225 to 330** | |

Code total: about 2,000 lines, roughly 11% of `core/` (18,440 lines).

### Data

- `seeds/level_words.csv`: the 19 carrier rows (AmTrust 3, biBERK 4, Chubb 4, CNA 3, Hartford 1,
  Travelers 4).
- 8 golden JSON files of pattern output (47,420 lines): amtrust, appetite_rows, biberk, chubb, cna,
  hartford, hartford_class_list, travelers_contractors. They retire with their golden tests.

### Tests that would retire (about 2,300 lines, 17 files; each through a golden file plus an ADR line)

Largest: `tests/golden/test_real_guides.py` 385, `tests/unit/test_classifier.py` 300,
`tests/integration/test_hartford_class_list_ingest.py` 216, `tests/golden/test_hartford_class_list.py`
216, `tests/unit/test_segments.py` 145. Some may shrink rather than go. A test is never deleted or
weakened outside that route.

## Reconciling ADR 0054 with the reader's imports

ADR 0054 deletes `level_words.py` and `wording.py`. The reader imports from them today: `resolve_level`,
`Key`, `LevelRow` (`grid_rows.py`, `sections_rows.py`, `reader_run.py`) and `norm`,
`UNKNOWN_CONFIDENCE`, `BOTH_MARKS` (`grid_rows.py`, `sections_rows.py`, `legend_collect.py`). Read
together: the generic parts move to a neutral module first, then both files are deleted. The reader's level
table comes only from confirmed entries (`confirmed_levels.level_table`), never from the seed or `LEVELS`.

## What stays

- The reader's cell-placement path: `core/chunking/grid.py`, `cell_match.py`, `page_key.py`,
  `signature.py`, `label_beside.py`, `marks.py`. `grid.py` is not the old matrix code.
- The reader: `grid_rows.py`, `sections_rows.py`, `confirmed_levels.py`, `reader_ingest.py`,
  `read_document.py`.
- The general enrichment tiers other than tier3: `tier1_structural`, `tier2_dictionary`, `deterministic`,
  `run`, `jurisdictions`, `doc_scope`. (A first draft of this ADR kept tier3 too; that contradicted the
  2026-12-13 approval and is corrected.)

### Shared numbers measured on few carriers (stay; listed, not removed)

Not carrier branches, but measured on a few carriers, so a new carrier can miss them silently. Per the
2026-12-13 ruling each is listed in `docs/verify.md` as "measured on one document or carrier", so a blind
test break points at it:

| Where | Measured on | Who relies on it |
|---|---|---|
| `marks.py` mark size 5-30 pt | Chubb 9 pt, Travelers 11 pt | The reader's grid path |
| `spacing.py` word gaps | 21 Hartford guides, 11 PDFs | The parser, every document |
| `render.py` thresholds | Chubb "+" image | Rendering |
| `Settings.WrapGeometry` | 6 pattern documents, by eye | Wrap rule (off in live) |
| `doc_scope.py` title rule | Hartford state-guide titles (written as a shape rule) | Enrichment, every document |

## Steps, in order

| Step | What | Gate |
|---|---|---|
| 1. Inventory | Done read-only for imports, rows and tests (above). Still open: coverage to prove dead code; what `tier3_classifier.py` still writes and whether `classify_enabled` is on. | Owner approves the proven list. |
| 2. Close the P5 gaps | Text-status tables, letter-mark keys, Hartford CO and GA text layers, the 80 Travelers classes, Chubb copy 6 and the Chubb portal guide; a repeatable `ops` parity report. | No document loses classes or rows. |
| 3. Levels for the 37 | Owner confirms legend, line and heading entries BEFORE the switch (one chance per document, ADR 0050 addendum). | Level comparison against the old rows, as far as possible. |
| 4. Switch | Reader runs on pattern documents; re-baseline each source under a new reader version, one at a time. | Per-document gate, a prediction first, owner approval, pending ops 0. |
| 5. Shadow period | Both paths for an agreed period, pattern rows kept. | 0 differences left unexplained. |
| 6. Move helpers and replace decline | Generic parts of `wording.py` and `level_words.py` to a neutral module; `can_express_decline` fed by confirmed legend entries; `vision.py` off `statements.py`. One concern per commit. | Full suite and `make lint` pass. |
| 7. Delete | Smallest first, one concern per commit: carrier tables and CSV rows; `rows`, `segments`, `matrix`; `class_list`, `checks`, `legend`, `statements`; `appetite_rows`, `note_scope`, `legend_scope`; `tier3_classifier`; then `wording.py` and `level_words.py`. | After each: unit, integration, golden, isolation, `make lint`, coverage at or above the floor. |
| 8. Tests | Retire tests of deleted code only through a golden file plus an ADR line. | ADR written. |

## Constraints

- Invariant 3: the switch is a re-baseline under a NEW reader version; a single crawl never deletes a chunk.
- Never invent carrier appetite content for a fixture. Existing real-document fixtures stay.
- ADR 0055: new layout code only where the LLM reader plus verification cannot do the job.
- No `if carrier ==` branch is added at any step.

## Open

- A blind proof should come before step 7, because deletion removes the fallback. P8 (new-carrier drill)
  is parked: Markel disallows automated fetch and the other candidates are HTML with `html_enabled` off.
  The 2026-12-13 blind sample (10 random never-studied GLOBAL documents, 5 open and 5 held out) may serve;
  whether it was scored is not checked.
- Human confirmation per document is the main cost of step 3 and grows with each carrier.
