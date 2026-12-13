# ADR 0055: grid-cell meaning for the page reader, by measured geometry (owner plan P4b)

Status: **owner-approved design 2026-12-13; B1 built for owner review.** Follows ADR 0038, 0050, 0053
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
