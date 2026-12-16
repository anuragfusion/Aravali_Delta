# ADR 0058: table cells read by the model, checked at a point by code ("the model points, code checks")

Date: 2026-12-16. Status: **owner-approved design 2026-12-16 (D1-D6 all as recommended); T1 next.**
No code is written yet. Each step T1-T8 still needs the owner's approval before it starts. Follows ADR 0050, 0053, 0054,
0055, 0057.

## Context

The P6 switch preview (ADR 0057, `ops/switch_preview.py`) on the pilot (AmTrust x2, biBERK) gave:

| Document | Pattern rows | Reader rows | Where the reader loses them |
|---|---|---|---|
| AmTrust small business (4 pages) | 504 | 24 | `no_header` 248, `key_looks_incomplete` 208 |
| AmTrust BOP (21 pages) | 1,806 | 132 | `key_looks_incomplete` 875, `no_header` 330, `two_marks` 180 |
| biBERK (15 pages) | 1,603 | 0 | every key refused: letter keys ("Y=Yes") are not keys (ADR 0055 B1) |

Read-only probes (2026-12-16) found three causes, none carrier-specific:

1. **A shape outside the table becomes a table mark.** `grid._split` takes every mark right of a label
   column at any height. A logo at the foot of the page widened the table into a side text column, and
   each side-column line between two rows split the table; every block after the first had no header.
2. **The completeness guard counts the wrong kind of key.** Cells printed as a coloured font character
   ("■") matched a key of DRAWN swatches; guard B8 compared the cells' glyph colours (3) with the GLYPH
   keys (1, a footnote asterisk) and made every cell unknown.
3. **Letter keys are refused by design.** ADR 0055 B1: "a letter or digit is never a token (the 'Y=Yes'
   text keys stay on the pattern path)".

Each could be patched. But the cause under all three is the same: **code searches the page for marks
and infers the table from them.** Any coloured thing on a page is a candidate, so every new layout
brings a new way to be wrong. Patching each one is the loop ADR 0055's anti-loop rule warns about, and it
cannot reach unseen documents.

## Decision (proposed)

Invert the table step. **The model says where each value is; code checks only that point.**

1. **A third reader half, `tables`,** reads each page with a generic prompt (no carrier wording, no
   layout described as a carrier's). It returns, per table on the page: the column headers as printed,
   and per row the row label as printed and, per column, what is printed in the cell: TEXT exactly as
   printed ("Y", "N/A", "✓", "Decline"), or a MARK (a short free description, kept as a hint only), or
   nothing. It never returns a level, a line code, a tenant, authority, scope or state.
2. **Code checks every cell at one point**, by reading the page, never by trusting the reply:
   - the row label is placed on the page (the existing `grid.place_labels`, wrap rules included);
   - the column header text is found on the page above the table's first row, once (a header found
     twice, or not at all, gives a gap);
   - the cell is the box at (row band x column band), the bands measured from the placed labels and
     headers on THIS page;
   - a TEXT cell: the same text (reader normalisation) is printed inside that box on the text layer;
   - a MARK cell: exactly one mark (drawn or glyph) inside that box, measured (`signature`, `render`) and
     matched to the swatch measured beside a legend wording (`page_key`, `cell_match`, unchanged);
   - anything that does not check out is a gap with a named reason. Nothing is guessed.
3. **Meaning is unchanged:** a legend wording becomes a level, and a column header becomes a line code,
   only through a named person's confirmation (ADR 0050, 0054). A text cell ("Y") means what the
   confirmed legend entry printed beside "Y" means.
4. **Every row carries evidence:** page, row label box, header box, cell box, and the printed text or
   the measured signature.

Why this reaches unseen documents: code no longer has to recognise a table. It checks only facts it can
measure (text at a point, colour at a point), so a logo, a sidebar, a letter key, a glyph against a
drawn key, or a new layout does not change what is checked. The model does the part that varies with
layout; code does the part that must be right.

### What this keeps, and how it stands with the rulings

| Ruling | Kept by |
|---|---|
| A model never gives a level (2026-12-11) | The reply has no level field; a level comes only from a confirmed legend entry |
| Cells matched to the legend by measured geometry, never by a model's hint (2026-12-11) | A MARK cell is matched by measurement; the model's mark description is never read for the match |
| Invariant 12: chunk text is data; output schema-checked; evidence verified in code | Closed schema, delimited page text, every cell checked on the page |
| Locality whenever verification moves to page text (ADR 0055 ruling 1) | Every check is at the cell's measured box |
| No carrier formats in prompts | A prompt test refuses carrier names, as `test_sections_schema` does today |
| Unknown is a gap (invariants 2, 6, 17) | Every failed check is a named gap |

## Owner decisions (2026-12-16: yes to all six, as recommended)

- **D1. The model names the row and the column of a cell; code checks that point.** This amends the
  2026-12-11 ruling's reach: matching a mark to the legend stays measured, but the model now says WHICH
  row and column a cell belongs to. Recommended: yes; without it the table step stays a mark search.
- **D2. Text keys ("Y=Yes", "✓ = Target") move from the pattern path to the reader.** Reverses ADR 0055
  B1's letter rule. A text cell is matched to the legend entry whose printed mark is that same text,
  measured beside the wording on the page. Recommended: yes; it is what lets biBERK-like guides leave the
  pattern code.
- **D3. Which pages the `tables` half reads.** (a) every page, the model returns no table where there is
  none; or (b) only pages where the sections reader found classes. Recommended: (a), simplest and
  generic; cost about $0.007 a page.
- **D4. Stored replies for `tables` under their own version key,** so the 348 pages already stored
  (82 documents, `r26370ade07be`) are not read again. Recommended: yes. A new `tables` version is still a
  new reader version for invariant 3 (a re-baseline under it is exempt from the 30% halt, not from any
  other rule).
- **D5. The blind-test bar** (below). Proposed: 0 wrong cell values in the eye-checked sample; at least
  90% of visible cells accounted for (a row or a named gap); no document losing rows against today.
- **D6. What retires once T6 passes.** Proposed: the mark search in `grid.py` (`_split`, `_blocks`,
  `_breaks`, `_pitch`-based bands) and guard B8 in `grid_rows.py`, through ADR 0056's route (a golden
  plus an ADR line per retired test). `page_key`, `signature`, `cell_match`, `render`, `marks` stay.

## Plan

Each step: tests first, mutation-checked, one concern per commit, owner approval before the next.

| Step | What | Files (new or changed) | Size | Gate |
|---|---|---|---|---|
| T0 | This ADR | `docs/decisions/0058-…` | | Owner rules D1-D6 |
| T1 | Schema and prompt | `core/chunking/tables_schema.py` (closed schema, prompt, version) | ~120 | Schema tests: closed, off-schema rejected, no level/tenant/authority/scope/state field, prompt names no carrier, page text delimited |
| T2 | The point check | `core/enrichment/table_cells.py`: `locate_header`, `cell_box`, `check_text_cell`, `check_mark_cell` (pure; reuses `place_labels`, `page_key`, `cell_match`) | ~250 | Unit tests on synthetic pages (fictitious labels): logo below, side column, letter key, glyph cell against drawn key, header twice, header missing, two marks, empty cell |
| T3 | Document step | `core/enrichment/table_reader.py`: keys once per document, every page checked, counts; rows and queue reuse `grid_rows.apply_grid` (as built: no `table_rows.py`). `grid_rows._NOT_IN_GRID` takes the row and header refusals | ~120 | Unit tests; a cell with no confirmed level or line is a gap, never a row |
| T4 | Wiring, off by default | `read_document.py` (third half, own version key, D4), `reader_ingest.py`, `Settings.reader_tables_enabled = False`, migration only if the reply key needs a column | ~80 | Full suite; `ops/switch_preview` unchanged and reused |
| T5 | Paid read and replay | `ops/reread_pages.py` gains the `tables` half; read the pilot (40 pages) and the 23 reader sources | ~$2.50 | Pilot passes the per-document gate; no reader source loses a row; every change listed |
| T6 | Blind test | 5-10 matrix documents never used in T1-T5, half held out, scored once, no tuning after | ~$1 | D5 bar |
| T7 | Switch on, then P6 | Owner sets `reader_tables_enabled`; P6 per source (ADR 0057) | | Per source: preview, prediction, approval, pending ops 0 |
| T8 | Retire | D6 list, through ADR 0056 | | ADR line per retired test |

Cost estimate: T5 about 380 pages, T6 about 150, all 37 pattern documents later about 450 pages;
under $7 in all at about $0.007 a page (one call per page for the new half).

## Honest limits

- **Scanned PDFs** (no text layer): a text cell cannot be checked, so it is a gap until an OCR text layer
  exists (not in this ADR).
- **Charts, images of tables, rules in prose across pages:** gaps here; prose stays with the sections
  reader.
- **HTML pages** need the HTML path (`html_enabled`), a separate piece of work.
- **The model can miss a table or a row.** A missed cell is not a wrong value; it shows as a gap in the
  coverage count (visible classes against rows plus named gaps), which T6 measures.
- **The model can mis-assign a column.** The point check refuses it unless the claimed header really
  sits above a box holding the claimed text or a measurable mark. A wrong assignment that happens to
  land on a real cell of the same value is not caught; T6's eye check is what measures that rate.

## Not decided here

- Whether the sections reader's own rows (prose) change: they do not.
- Any carrier-specific rule: none is allowed at any step.
- The logo patch to `grid._split` (cause 1 alone): not built; this ADR replaces it if approved.

## T5 results and owner rulings (2026-12-16)

Paid read of the tables half: 26 sources (the 3 pilot + 23 reader sources), 202 of 202 pages stored, $0.28.
Fixes found by replaying the pilot (all generic, each with named tests): a column name also printed in
the page title is the copy on the header row; keys printed in one run ("Key: Y=Yes N=No"); a row label
the parser split into runs on one line.

| Document | Pattern rows | Reader rows | Wrong values |
|---|---|---|---|
| AmTrust Small Business | 504 | 504 (PASS) | 0 |
| AmTrust BOP | 1,806 | 1,506 | 0 |
| biBERK | 1,603 | 1,558 | 0 |

**Owner ruling (anurag, 2026-12-16): text keys ignore letter case.** A cell printed "y" under the key
"Y=Yes" reads as that key (biBERK page 9, Home Furnishings Store, WC; the pattern path skipped it). The
alternative, a gap, was declined: no key seen so far gives case a meaning. Revisit if one does.

## T6 blind test: pre-registered before any read (owner approved 2026-12-16)

Code frozen at `2878e5a`. No rule changes during T6; a failure is reported with its cause, and any later fix
is re-tested on a NEW random pick, never on these documents.

| Tier | Meaning | Source | Document |
|---|---|---|---|
| A | never used by any tuning (sections or tables) | `01a250da-ba45-7558-a709-2fd70a0b0a78` | Travelers Industries Appetites |
| A | never used by any tuning | `01a25685-9bc8-72aa-bcd1-717b3d3c3c9d` | Chubb portal appetite guide |
| B | table reader never saw it; a same-carrier layout was in older reader tuning | `01a25685-9bc7-7252-903a-de63c831e699` | Chubb California small business |
| B | random: Python `random.Random(58).sample`, 2 of the 20 Hartford state guides in the P6 list, NV excluded (tuned on) | `01a23d35-224a-71b4-afe3-ba8aedb74ac1` | Hartford NC/SC |
| B | (same draw) | `01a23d35-21d5-759c-bd9b-d9cc39b96f09` | Hartford MD/VA/WV |

**Bar (D5), per document:** 0 wrong values (every level difference checked against the printed page);
at least 90% of the pattern rows accounted for (exact, or a cut-short pattern name); no document worse.
Also: the 23 reader sources lose no row with the table step on.
Run with `--blind` (the switch gate skipped; the sources stay unswitched and live ingest is untouched).

## T6 result (2026-12-17): FAIL, recorded as measured

Read: 5 documents, 91 pages, all halves stored after re-reading 5 failed halves; $0.65 total. Code at `52db0a0`
(frozen; nothing changed during T6). Counts are the table step's own, from stored replies, `--blind`.

| Document | Cells the model gave | Cells matched to a key | Wrong values | Accounted for | Main reason |
|---|---|---|---|---|---|
| Travelers (A) | 1,988 | 0 | 0 | 0% | `no_key_on_page` 1,856 (legend keys refused: `no_mark_beside_wording`, `repeated_key_disagrees`) |
| Chubb portal (A) | 11,728 | 0 | 0 | 0% | `no_key_of_this_signature` 9,672 |
| Chubb California (B) | 520 | 0 | 0 | 0% | `key_looks_incomplete` 190, `no_key_of_this_signature` 232 |
| Hartford NC/SC (B) | none | 0 | 0 | 0% | no table found |
| Hartford MD/VA/WV (B) | none | 0 | 0 | 0% | no table found |

Regression, 23 reader sources, table step off vs on: 3 lose rows (bar: none). QBE manufacturing grid 550 to
525 (a header found twice on one page); Hartford healthcare pro 19 to 0 table hits (headers twice or not
found); a Hartford state guide 2 section rows dropped (text cells matching no key still mark the class as in
a grid). One source skipped (a missing stored page, before T6).

**What held:** 0 wrong values everywhere; every failure is a gap. The model found the tables and code placed
the rows and headers for most cells. **What failed:** matching a cell's mark to a legend key. That step is
ADR 0055's key measurement (`page_key`, `label_beside`), whose distances are `VERIFY` values fitted by eye on
six carriers' layouts: on unseen layouts no key is measured. It is the last layout-tuned piece on the table
path. Owner (2026-12-17): plan option 1, the person confirms the measured mark groups themselves, with no
legend geometry. Any fix is judged on a NEW random blind pick, never on these five.
