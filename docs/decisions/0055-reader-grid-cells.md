# ADR 0055: grid-cell meaning for the page reader, by measured geometry (owner plan P4b)

Status: **owner-approved design 2026-12-13; B1-B5 built; B6 (wiring, signals) built for owner review; B7 (rule C bug fix) built; B8 (key completeness guard) built.** Follows ADR 0038, 0050, 0053
and 0054.

## Context

On some guides the appetite for a class is not a word but a MARK in a (class row x line-of-business
column) cell: a drawn circle (full, half, empty), a coloured square, a coloured bullet. The meaning is
printed once, in the page's key. The page reader (sections-v1) reads class labels and the legend reader
reads the key's wordings; neither can say which mark sits in which cell. P4b adds that in code: the
cell's mark is matched to the swatch measured beside a key wording on the SAME page, by measured
geometry and rendered ink, never by what a model says a mark looks like.

Build order: **B1** page_key, **B2** signature fixes, **B3** grid, **B4** grid_rows, **B5** sections_rows
split and page-text verification with locality, **B6** wiring and signals.

## Owner rulings (2026-12-13), and the step that implements each

1. **Page-text verification needs locality. (B5)** A class may be verified on PAGE text when a
   quarantined chunk swallowed it, but only with locality: its row-label position. **General rule for
   the whole reader:** whenever verification moves from chunk text to page text, a locality check is
   required. Headings and printed statuses already do this; grid classes are the third case; a fourth
   must not skip it.
2. **Glyph against drawn only when the page's colours are distinct. (B2, B4)** A glyph cell may match a
   drawn swatch (or a drawn cell a glyph swatch) ONLY when every swatch colour on that page is distinct;
   otherwise the cell is unknown. The condition is read off the document, never off the carrier.
3. **Unmeasurable marks stay unknown and are counted. (B4, B6)** A mark that cannot be measured (grey or
   otherwise non-chromatic, no rendered pixels) gives an unknown cell and is counted in a signal.
4. **`swatch_ink_band = 0.17`, `# VERIFY`. (B2 setting, B6 signal)** Measured on three documents'
   carriers only. A near-miss count goes with it: marks inside the band but close to its edge.
5. **Rule C holds: one legend for the whole document; a conflict stays unknown. (B6)** Note: the earlier
   census looked for the WORDS "legend"/"key", so it missed colour legends with no such word. Penn
   National's key is read on 33 of 80 pages.
6. **No code-measured "class | column: wording" pairing printed in chunk text, for now. (B6)**

## B1: `core/chunking/page_key.py`

`page_keys(page, image, wordings) -> PageKeys(keys, refused)`; each `Key(wording, sig, how)`.

- **Input is wordings only.** The legend reader's `mark` string ("●", "filled dark blue circle") has no
  way in: it never creates or chooses a key (ADR 0050's hint rule, now structural).
- **Measured beside the wording.** A drawn swatch or coloured glyph whose label to its right
  (`label_beside.label_after`) reads as the wording, or a text token: a single symbol character printed
  immediately left of the wording, as its own word or as the first character of the wording's run. The
  token CARRIES ITS COLOUR (the run's colour as the parser reports it): a first prototype without colour
  gave every Penn National cell the first wording. A token is a symbol (`marks.is_symbol_char`), an
  asterisk, or non-ASCII punctuation such as "•"; a letter or digit is never a token (the "Y=Yes" text
  keys stay on the pattern path).
- **Reader normalisation.** Wordings are compared with `sections_rows.text_forms`, the normalisation the
  legend and section candidates are verified with. `signature.entry_swatch`'s NFKC + casefold misses an
  en dash against a hyphen.
- **A key printed twice** on one page (two stacked tables) is one key only if the copies agree: the same
  glyph and colour and, for drawn swatches, inks no farther apart than half the smallest ink gap between
  swatches of different wordings on that page (equal inks always agree). Otherwise
  `repeated_key_disagrees`.
- **Two different wordings, one signature: neither gets a key** (`same_signature_two_wordings`).
  "Different" is after normalisation.
- Other reasons: `no_mark_beside_wording`, `wording_has_no_words` (a wording that normalises to nothing,
  such as "●"), `mark_not_measured` (a drawn swatch and no rendered page).
- **No new constant.** Every threshold is read off the page or is an existing one of `label_after`.
- `label_after` and its helpers moved out of `legend.py` into `core/chunking/label_beside.py`, unchanged;
  `legend.py` imports them back, so the pattern path's output does not change. They are not in
  page_key.py as planned: page_key imports signature, and signature needs `label_after`, so that would
  be an import cycle.
- Real-document check: the QBE consumer-goods grid (tests/golden/test_page_key_real.py, pinned in
  tests/golden/samples.json) gives its three printed wordings, one colour, three distinct inks, nothing
  refused.

## B2: `core/chunking/cell_match.py` (pure, not wired)

`match_cell(image, mark, keys, band, near_edge) -> CellMatch(wording, reason, near_miss, measured,
ink_distance)`; reasons are the module's `REASONS`.

- `signature.match_swatch` takes optional `owners` (each swatch's wording): two swatches with one glyph
  signature match only when the owners say it is one key printed twice; otherwise, and when owners are
  not given, `same_signature_two_wordings`. Nothing in the pattern path calls match_swatch (only tests
  and now cell_match), so no golden output can change.
- `snap_colour` (limit: half the smallest distance between the page's distinct key colours, all key
  kinds) runs before `render_checked` (the rendered colour is used only when nearer another key colour
  than the mark's own); `verify_render` is unchanged.
- Drawn marks: nearest same-colour key by ink within `swatch_ink_band` (0.17), a tie is unknown;
  `swatch_ink_near_edge` (0.02) flags a near miss. Glyph cells: same glyph and colour; cross-kind by
  colour only when every key colour is distinct (an uncoloured key makes them not distinct). A glyph
  cell never matches a glyph key of another token even of the same colour.
- QBE consumer-goods: 123 marks in the key colour all match (75/32/16), 0 near misses, largest ink
  distance 0.074; one footer mark of another colour has no key.

## Left for B2 (done above)

- `signature.match_swatch`'s glyph branch takes the FIRST swatch with the same token and colour; two
  wordings with an identical glyph signature give the first wording. page_keys refuses that case, but
  match_swatch itself still has the latent bug.
- `signature.entry_swatch` keeps its NFKC + casefold comparison; page_keys supersedes it for the reader.

## B3: `core/chunking/grid.py` (pure, not wired)

`place_labels(page, labels, wrap) -> Placement(boxes, refused)`; `grid_cells(page, placed, marks) ->
tuple[GridCell(label, header, mark, reason), ...]`; reasons are the module's `REASONS`.

- **Placement is the locality of ruling 1.** A label places only when the text layer prints it exactly
  once as WHOLE runs (one run; with `wrap`, runs stacked by label_wrap's rule, and the runs' whole text
  must equal the label). Inside a longer run: `label_not_placed`; twice: `label_found_twice`. B5 reuses it.
- **Table blocks.** Placed labels cluster into label columns by left edge (within their median height);
  a column splits into blocks at a text line between two labels, over the marks' x-range, with no mark
  on it. Each block reads its own headers, never above the previous block's last label.
- **Cells.** Row band = midpoints to the neighbouring placed labels; the one mark must also lie within
  the label box +- half the block's mark-row pitch (`outside_band`). Two marks in a band are `two_marks`
  even when one is outside the pitch guard (an unplaced row between two placed ones stays unknown).
  No mark: `empty`. A block with no mark: `no_columns`.
- **Headers** are text-layer words only: the rotation-0 words above the block whose span holds the
  column centre and no other column's, walked upward while a line is within its own height of the one
  below; a rotated run matched by `headers.match_rotated` wins when there is one. That reuses its
  carrier-fitted constants unchanged (140 pt above the top, 0.6 x spacing, `_LINE_TOL` 4 pt).
- Real documents (recorded reader labels): QBE consumer-goods 24/24 placed, 24 ok cells under each of the
  five printed headers (tests/golden/test_page_key_real.py). Known limit: a mark-free text line between
  two placed labels (for example an unplaced row whose cells are all text) would start a block and be
  read as its header.

## B5: page-text verification with locality, for classes (`core/enrichment/sections_rows.py`)

**The general rule (ruling 1, reader-wide).** Whenever a reader check moves from the chunk's text to the
PAGE's text, existence on the page is not enough: the check must also prove WHERE on the page. Headings
do it (`heading_above`: above every class of the section), printed statuses do it (`status_in_row`: in
the label's own row), and B5's grid classes do it (`grid.place_labels`: printed exactly once as whole
runs). A fourth case must bring its own locality check; the rule is item 4 of sections_rows.py's module
docstring so it cannot be missed.

- **Part 1, a pure move.** The output types (`Context`, `PageGeometry`, `SectionRow`, `SectionCondition`,
  `SectionRowCondition`, `Unverified`, `SectionDrafts`) moved to `core/enrichment/sections_types.py` and
  are re-exported from `sections_rows`, so every import still works. The suite ran unchanged on that
  part alone (2788 passed, lint clean).
- **When a class may verify on the page.** All of: (1) the chunk check says `not_in_chunk` (neither the
  chunk's text nor the wrapped rule; `label_split_across_chunks` never moves to the page); (2) the label
  is on NO chunk of the page; (3) the page holds a quarantined chunk and THIS chunk is the page's first
  one (the chunk that swallowed the table's words, so each such class is verified once per page and its
  row cites that chunk); (4) the label is on the page's reading-order text; (5) `place_labels` places it.
  Printed twice (`label_found_twice`) or only inside a longer run (`label_not_placed`) stays unverified
  with its existing reason, `not_in_chunk`. No geometry: closed.
- **Marked, not hidden.** Such a class is `SectionDrafts.page_located`; its rows carry
  `SectionRow.verified_on = "page_located"`, and a written reader row's provenance gets
  `("verified_on", "page_located")` (only when set: chunk-verified rows' provenance is unchanged).
  The section chunk's TEXT rule is unchanged (verified spans only); the marker rides on its rows.
- **Count.** `classes_verified_on_page` in the read's counts (`derive`), once per page.
- **Not extended.** Conditions, row conditions, statuses and lines keep their own checks: a condition
  printed on the page but in no chunk stays `not_in_chunk`.
- **Version.** `SECTIONS_VERSION` s1 -> s2 (ADR 0053: any change to how section chunks are built bumps
  it), so a grid document read under s1 can get its section chunk by a re-baseline of the same bytes.
- **Real document (QBE consumer-goods grid, recorded reply).** Page 1 has two chunks: the quarantined
  grid placeholder and one prose chunk. Without a quarantined chunk (as before B5): 0 of 24 classes
  verify (24 `not_in_chunk`), no section chunk. With it: 24 of 24 verify on the page, 0 unverified, and
  one section chunk prints all 24 labels (tests/golden/test_reader_page_located_real.py).
- **Left for B6.** The QBE section's printed line is the joined column-header string ("Auto General
  Liability Property Umbrella Workers' Comp"); it verifies on the page, so the 24 page-located rows sit
  under it and it is queued as a `lob` candidate. No row is written without a confirmed code, but B4's
  ruling (the joined header must not be used for a grid class) is enforced only once grid_rows is wired.
  `classes_verified_on_page` is in the read's counts, not yet in the run's `reader_counts`.

## B6: the grid step in the reader run, and its signals

**Wiring** (`core/enrichment/reader_ingest.py` `llm_read_silent`, `grid_rows.apply_grid`). After the
section step (`verified_sections`, which `section_chunks` now wraps), every page with a verified class
is checked for a grid WITHOUT its image (placement and marks are the text and vector layers): some
class placed in a table block that holds marks. Only those pages are read cell by cell, with the page
image. A grid page is rendered even when both reply halves are stored (rendering is not a model call:
zero model calls with stored replies); a page already rendered for the model is not rendered again.
The key's wordings are every verified legend wording of the DOCUMENT (rule C: one legend); page_keys
still keys a wording only where its mark is measured beside it on that page.

- A section with a class in a grid is a **grid section**. Its grid classes' section rows (under the
  section's line) are dropped (`section_rows_off_grid`, counted `grid_section_rows_dropped`); its cells
  give the rows (`rows_from_cells`: column header, confirmed code, confirmed level). Its classes NOT in
  the grid (label not placed, printed twice, no marks) keep their section rows.
- **Queue.** The column headers are queued as `lob` candidates. A grid section's own printed line (the
  joined header string) is NOT queued unless a non-grid section of the same page printed the same line;
  each such line is counted `grid_section_line_ignored`. A code a person confirmed for the joined line
  earlier gives a grid class no row (tested).
- **Rows on the section chunk.** The cell rows sit on the section's chunk after its kept section rows.
  The chunk's TEXT is unchanged (verified spans only; no "class | column: wording", ruling 6).
- **Fail closed.** `ReadConfig.cells = None` switches the step off (the run sets it from Settings);
  then nothing differs from s2 but the version.
- **Version.** `SECTIONS_VERSION` s2 -> s3: the rows built for a section change.

**A drawn fill is not a second mark** (`read_cells`). Measured on Penn National (below): a token printed
on a coloured cell fill gave `two_marks`, because the fill is a drawn shape of mark size. A drawn shape
that wholly holds a glyph or token mark is now that mark's fill. Containment only: no threshold, no
carrier. Risk: a key whose drawn swatch carries a glyph that is NOT the meaning would lose the swatch;
the key is read the same way, so cell and key still agree, and a glyph with no key of its own is unknown.

**Counts.** In the run's `reader_counts` (ingestion_runs, migration 0044), every one present at zero:
`classes_verified_on_page` (was only in the read's counts); `grid_cells`, `grid_cell_hits` (a cell
whose mark matched a key wording), `grid_cells_empty`, `grid_near_miss` (ruling 4),
`grid_status_and_cell_disagree`, `grid_rows_written`, `grid_rows_no_code`, `grid_unknown` and
`grid_unknown_<reason>` for every reason a cell in a grid can be unknown (`two_marks`, `outside_band`,
`no_header`, `no_key_on_page`, `unmeasurable_mark` (ruling 3), `no_key_of_this_signature`,
`same_signature_two_wordings`, `cross_kind_colours_not_distinct`, `no_band`, `ink_outside_band`,
`ink_tie`), `grid_section_rows_dropped`, `grid_section_line_ignored`. A cell hit is a verified row:
it is added to `rows_verified`, `rows_written` and `rows_no_code`, so the confirm queue's `waiting`
and the batch signal `reader_rows_no_code` include grid rows without a code. **Batch signals** (printed
after every batch, each source's last `ok` run): `reader_grid_unknown`, `reader_grid_unmeasurable`,
`reader_grid_near_miss`.

**Real document: QBE consumer-goods grid** (tests/golden/test_reader_grid_real.py; the recorded sections
reply, a TEST stand-in legend half with the three printed wordings, the real renderer; zero model calls,
page 1 rendered once for the grid). Before B6 (s2): 24 page-located section rows under the joined line
"Auto General Liability Property Umbrella Workers' Comp", which was queued as a `lob` candidate.
After: 24 classes verified on the page; 120 cells, 120 hits, 0 unknown, 0 near misses; with no
confirmation 0 rows and 120 `rows_no_code`; the 24 section rows dropped, the joined line not queued
(`grid_section_line_ignored` 1); the five printed headers queued instead. With TEST confirmations (a
code per header, a level per wording, and a code for the joined line): 120 rows, all `level_source=cell`,
each under its header's code, 74 / 31 / 15 by level (as B4 measured); the joined line's code gives none.

**Penn National white bullet (owner question).** Measured (document 01a259d8-3272-..., 76 pages, from the
dev store; not a committed sample). Page 5's key is three coloured "•" text tokens: 949f75, eea852 and
ffffff ("Not a desirable class", a white token printed on a red drawn swatch; the swatch gets no label,
its text run starting 4.3 pt left of the swatch's right edge, so the white token is the key). Page 5's
text layer holds 56 green-grey, 3 amber and **0 white** "•" in its cells, and its render shows no red
cell: **"Not a desirable class" matching 0 cells on page 5 is correct**, not a bug. Where white cells
exist they are read: each is a word "•" coloured ffffff, `_token_marks` takes it (glyph_marks does not:
"•" is punctuation), `match_cell` matches it by glyph and colour (a glyph mark is never render-checked,
so white-on-red never reaches the no-ink path): pages 21 and 23, 3 of 3 and 5 of 5. Over the 54 grid
pages (crude text-layer labels standing in for the reader's): 112 white cell bullets, 34 matched; the
rest are unknown, never wrong:
1. **No key on the page.** The key is printed on odd pages only (27 of 54 grid pages print none): no
   token key, so no token mark, so `no_columns` / `no_key_on_page`. Carrying one page's measured key to
   a page that prints none (rule C) is NOT built; it is the largest remaining loss on this document
   and needs an owner ruling (what counts as the same legend, and a conflict test across pages).
2. **The fill counted as a second mark** (`two_marks`), on single red cells (pages 11, 29, 31, 33, 51):
   fixed by the general fill rule above, 34 -> 39 matched, `two_marks` 19 -> 14, the other wordings
   unchanged (1400 / 238); QBE unchanged (74 / 31 / 15).
3. Placement limits of B3 (a wrapped label not placed, `no_header` on one page): unknown.

**Left open.** Rule C across pages (item 1): fixed in B7. A page whose drawn shapes of mark size beside verified
labels form a "grid" without being one (for example drawn bullets) loses its section rows to unknown
cells and queues its "headers": unknown and queue noise, not a wrong row.

## B7: the document's key, not the page's (a bug fix under rule C, not a new rule)

Ruling 5 (rule C: one legend for the whole document) was already decided; B1-B6 still asked for the key
on the SAME page as the cells, so a grid page that prints no key left every cell unknown. That was a
bug against rule C. Fixed (`page_key.document_keys`, `reader_ingest._grid_cells`):

- **Where the key is measured.** Every page the legend reader's key was verified on, and every page
  with a verified class. Each key mark is measured on its OWN page's render (a drawn swatch's ink and
  colour are pixels of the page that prints it; a key page with a drawn swatch is rendered for that,
  zero model calls); each cell is measured, and render-checked, on its own page's render. Grid
  detection uses the same document key without images (a text token is found only through a key).
- **Rule C conflicts are unchanged, now across pages.** Copies of one wording's key on different
  pages are one key only by the existing rule for a key printed twice on a page (same glyph and
  colour; drawn inks within half the smallest ink gap between different wordings); otherwise
  `repeated_key_disagrees`. Two wordings with one signature anywhere in the document:
  `same_signature_two_wordings`. A refused wording has no key anywhere in the document; its cells
  stay unknown. Each refusal is counted once per run: `grid_key_refused_<reason>` (every page_key
  reason, present at zero). The cell reason `no_key_on_page` keeps its name (a stable count key); it
  now means the document has no key.
- **Page-local conditions about cells stay page-local, over the keys used.** Ruling 2 (a glyph cell
  may cross to a drawn key only when every key colour is distinct) and the colour snap limit are read
  off the document's keys, the keys actually matched against.
- **Count (risk 3).** `grid_pages`: the pages read as a grid.
- **Version.** `SECTIONS_VERSION` s3 -> s4 (rows built for a section change).

**Penn National** (document 01a259d8-3272-..., the dev store copy measured in B6, not a committed
sample; the same crude text-layer labels as B6; 54 grid pages). The key is three coloured "•" text
tokens, found identical on 28 pages (no conflict, nothing refused, no drawn key so no extra render).

| | before (page key) | after (document key) |
|---|---|---|
| grid pages with a token key / read as grid | 27 / 54 | 54 / 54 |
| hits (Target / Additional / Not a desirable) | 1677 (1400 / 238 / 39) | 3331 (2790 / 441 / 100) |
| white "•" cells matched, of 112 | 39 | 100 |
| empty | 406 | 641 |
| unknown: no_columns | 381 | 63 |
| unknown: no_header | 29 | 101 |
| unknown: two_marks | 14 | 23 |
| unknown: label_found_twice | 26 | 26 |
| unknown: outside_band | 3 | 0 |
| unknown: no_key_on_page | 3 | 0 |

The extra `no_header`, `two_marks` and `empty` are cells now found on the 27 pages that were
`no_columns`, read by B3's placement limits (unknown, never a wording). **QBE consumer-goods:
unchanged** (120 cells, 120 hits, 0 unknown, 74 / 31 / 15 with test confirmations; `grid_pages` 1,
nothing refused).

**Risk 1 guard (owner ruling, not built: QBE flags; replaced by B8).** Proposed: per page, distinct mark signatures
among the cells ((colour, round(ink)) for drawn marks, (colour, glyph) for glyph and token marks;
colour as the matcher snapped it) above the number of keys flags `key_looks_incomplete`. Measured
before building, as the ruling required: QBE flags at both precisions (1 decimal: 6 distinct vs 3 keys;
2 decimals: 20 vs 3), so all 120 QBE hits would become unknown. QBE inks by wording: Strong
0.679-0.753, Judicious 0.444-0.538, Restricted 0.219-0.258 (keys 0.689 / 0.464 / 0.235). Penn: 0 of
54 pages flag at either precision (token marks carry no ink). Stopped for an owner ruling.

## B8: the key's completeness guard (risk 1, owner-approved design)

The risk: the legend reader misses one wording, so the document has fewer keys, and a cell whose mark
belongs to the missed wording matches a same-colour neighbour inside the 0.17 ink band (or a glyph
cell's shade snaps onto a neighbour's colour): a WRONG wording, not unknown. B7's first guard (distinct
(colour, round(ink)) among cell marks) flagged QBE, because ink spreads within a kind. Built instead:

- **Token / glyph marks, per page** (`grid_rows._glyph_incomplete`). The distinct (glyph, colour)
  signatures among the page's ok cells' token/glyph marks, each in its OWN printed colour (before
  `snap_colour`: snapping is how a missed wording's nearby shade would become its neighbour's), against
  the number of glyph/token keys. More signatures than keys: every token/glyph hit on the page is unknown.
- **Drawn marks, legend side, per document** (`page_key._drawn_incomplete`, `PageKeys.drawn_incomplete`).
  On every page that prints a copy of a drawn key, the measurable drawn swatches (chromatic, rendered
  ink) with a label beside them (`label_after`, the same anchors `document_keys` reads keys from) that
  stand in a drawn key's ROW or COLUMN. **Vicinity** = the legend block as measured: a swatch whose box
  overlaps a drawn key swatch's box vertically (same row) or horizontally (same column) on that page. No
  distance, no constant, no ink rounding, no clustering. Their distinct labels (a label holding a keyed
  wording counts as that wording, so a key printed twice counts once) against the wordings with a drawn
  key. More: every drawn-mark hit in the document is unknown. A reader wording whose drawn key was
  REFUSED (e.g. `repeated_key_disagrees`) has no key, so its swatch flags too (its cells could match a
  neighbour the same way).
- **Effect.** Only HITS change: reason `key_looks_incomplete`, no wording, no row. A cell already
  unknown keeps its own reason. Counted `grid_unknown_key_looks_incomplete` (present at zero), summed as
  the batch signal `reader_grid_key_incomplete`. `SECTIONS_VERSION` s4 -> s5.
- **Known limits.** A missed wording whose swatch is not measurable (grey, faded, no rendered ink) is
  not caught (tested). A missed wording printed outside every keyed swatch's row and column (a key
  laid out irregularly) is not caught. Cross-kind (ruling 2): a glyph cell may match a drawn key by
  colour, but the glyph guard counts only glyph keys (as ruled), so such a page flags: unknown, not wrong.
  Two vector shades of one printed glyph colour (why snap exists) flag a page: unknown, not wrong.

**Measured.**

| | flag | cells / hits / unknown | key_looks_incomplete |
|---|---|---|---|
| QBE, stand-in legend (3 wordings) | no | 120 / 120 / 0 | 0 |
| QBE, the dev store's RECORDED legend reply (the same 3 wordings) | no | 120 / 120 / 0 | 0 |
| QBE minus "Strong Appetite" | drawn | 120 / 0 / 120 | 46 (74 ink_outside_band) |
| QBE minus "Judicious Appetite" | drawn | 120 / 0 / 120 | 92 (28 ink_outside_band) |
| QBE minus "Restricted Appetite" | drawn | 120 / 0 / 120 | 105 (15 ink_outside_band) |

Without the guard, "Judicious" missed gives 92 hits where only 89 cells (74 Strong + 15 Restricted)
are right: **3 cells would be WRONG** (the 3 near misses), which is risk 1 on a real document. The
guard turns them unknown. Golden: tests/golden/test_reader_grid_real.py (one case per wording).

**Penn National** (B7's harness, crude text-layer labels, 54 grid pages): unchanged, 3331 hits
(2790 / 441 / 100), white "•" 100 of 112, 0 `key_looks_incomplete`; glyph guard 0 of 54 pages flag
(raw colours, and snapped); the drawn guard does not flag with every key page rendered (no drawn
key). Penn's stored replies in the dev store lack one half (page 26), so the full stored-reply run
would need a model call and was not made.

**Other samples.** No other samples.json document has a recorded legend reply (fixtures or dev store),
so the guard cannot run on them without a model call. The dev store holds legend replies with
colour/glyph wordings for documents that are not samples; their bytes need object-store credentials
this run did not have.

## Step 3: a page heading's locality uses its VERIFIED classes only (owner plan, 2026-12-14)

- **Bug.** `sections_rows._section` passed every class the model proposed to `heading_above`, which
  is False as soon as one label is not printed. One unverified class cost the heading, and every
  verified class under it lost its level.
- **Rule.** One heading decision per section per PAGE (the heading is proven on the page's geometry).
  The labels checked are the section's classes that ANY chunk of the page verifies (`_verdict`: on a
  chunk, wrapped, or page_located; `_page_verified`, over `Context.page_chunks`, this chunk alone when
  they are not given). `heading_above` is unchanged: the heading must sit above every one of them. No
  verified class: not proven (fail closed). No constant, threshold or column band. Every chunk of the
  page uses that one verdict, so a class verified in two chunks gets identical rows, which
  `reader_ingest._verified` merges. `SECTIONS_VERSION` s5 -> s6.
- **Why not per chunk.** A first cut decided per chunk with that chunk's verified labels. A chunk
  verifying a subset (one class) could prove the heading while a chunk verifying the whole section
  could not, giving one class two rows that differ in heading and level (measured: 10 on AmTrust, 6/5/4
  on three Chubb documents, 3 of them reaching section chunks). `heading_above` only gets harder with
  more labels, so the page verdict never proves a heading some chunk could not, and the page set is a
  subset of every proposed label, so no heading verified before s6 is lost.
- **Measured** (per-document delta harness, stored replies, refusing gateway, label_wrap None, noise
  band 0; baseline at 81267f5). GATE: PASS. Guarded net: headings_verified +3, classes_verified +0,
  legend_kept +0, grid_hits +0; 3 documents improve, none drops; duplicate (line, class) section rows:
  0 on all 20 documents. This is what Step 0 predicted.

| document | change |
|---|---|
| IAT Insurance Group (…f2e25274ca02) | headings_verified +1, classes with a verified heading +11 |
| Intact Insurance (…61171634dadf) | headings_verified +1, classes with a verified heading +16 |
| The Hartford (…0621b6126a8a) | headings_verified +1, classes with a verified heading +2 |
| the other 17 | no change |

## Rule for new layout code (anti-loop, owner 2026-12-13)

New layout code (code that reads a page's geometry, like grid.py) is allowed only when BOTH:

- (a) real documents or the blind test show that the LLM reader plus code verification cannot do it;
- (b) the measurement needs pixels or geometry (a mark's colour or ink, a cell's position), not words.

Each such module gets its own ADR. It never names a carrier or a document. A new structure first tries
the LLM reader plus verification; it never starts as a copy of an existing layout module (no grid2.py).

## Blind test reporting (anti-loop)

The coming blind test (10 to 15 never-seen PDFs, half held out, no code change during the run, each
answer counted right / unknown / wrong) reports **grid-shaped documents separately from documents of a
never-seen shape**. A grid result says how far B1-B6 carry; it must not stand in for the reader's
result on new shapes. No blind-test entry or right/unknown/wrong script exists yet (PLAN.md, ops/):
the split is recorded here for whoever builds it, and nothing was built for it in B6.

## Addendum 2026-12-16: the wrap rule may only add labels (owner)

`Settings.label_wrap` stays None in live. Measured on the 79 reader documents (stored Haiku 5.5 replies, no
model call, rule off against rule on): 7 documents lost content with the rule on (5 QBE grids to 0-5 lines,
Hartford Healthcare Pro -27, AXIS construction -12). Cause: `wrapped_reason` called a label printed once in
ONE run "wrapped", so its reason was `label_split_across_chunks`, which skips the page-text fallback that
runs only for `not_in_chunk` (the page-located class then never verified). Fix: only a label over SEVERAL
runs is wrapped (`label_wrap.wrapped_reason`). `wrapped_occurrences` is unchanged: a label inside one run
still counts as found, as `test_an_unmarked_short_line_followed_by_another_item_is_not_a_wrap` says, and
grid placement relies on it. Measured after the fix: 0 documents lose content, 33 gain, 46 unchanged,
240 lines gained, grid cell hits +242. Guarded by `tests/unit/test_wrap_never_costs_a_label.py`.
