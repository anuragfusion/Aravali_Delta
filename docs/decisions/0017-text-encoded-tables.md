# 0017: Tables whose cells are text (glyphs, key symbols, letters)

Status: accepted (Phase C). Follows the held-out score of 2026-12-03 (0 of 3 unseen guides parsed).

## What the unseen guides showed
Three more ways to carry appetite, none of them a vector shape: coloured text glyphs ("■",
AmTrust), a font check-mark glyph with a one-line-per-symbol key (CNA), and letters Y / N / O / N/A
with a "Key: Y=Yes ..." line (biBERK).

## Decision
- **A mark is anything in a cell that carries appetite**: a coloured shape, a coloured symbol
  character, or a word that is one of the guide's key symbols. Marks carry `colour` and/or `symbol`.
- **Meaning comes from the guide's own legend or key, per mark**: by colour for a coloured mark, by
  symbol otherwise (`legend.entry_for`). A mark with no entry quarantines the table.
- **A text key** is `Y=Yes N=No ...` in one item, or lines that start with their symbol ("X Selectively
  or not written"), or a symbol with a label beside it. It needs two or more entries together: one
  stray "X marks the spot" is not a key. A key on one page governs the pages after it.
- **A pure symbol key ignores coloured shapes** (reported as `ignored_marks`); a pure swatch legend
  ignores symbols.
- **Group headings** (bold lines a little left of the labels) become each row's `section`; **notes
  columns** (a header right of the last mark) are read per row, and a first-row note may start above
  its marks. A note is never applied to the whole table: only text that starts inside the header
  block is a table caveat.
- **A document that yields no statements says so** (`no_statements`, warn). It was silent before.

## Measured
Seen guides after the build: AmTrust 504 of 504 (colours match the rendered page in 504 of 504), CNA
271 of 271, biBERK 1,603 of 1,603. These are NOT held-out: the code was written against them.

## Held-out (first run, nothing tuned): four fresh guides, 0 of 4 parsed
Markel (cards of bulleted lists), EMC (icon shapes on coloured rows, grey), QBE (bullet lists in
table cells), Builders Mutual (coloured letter boxes P / C / U with footnote stars). All four were
flagged; Builders Mutual built its 4 tables and quarantined them (unexplained glyph), the others
reported `no_statements`. See docs/verify.md.
