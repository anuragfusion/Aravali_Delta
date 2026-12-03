# 0016: Verify the parse against the rendered page

Status: accepted (Phase C). Follows the accuracy measurement of 2026-12-03 on the Chubb and
Travelers guides.

## The problem
Reconciliation on vector data alone cannot see a lie that is internally consistent. Chubb lays an
image over some squares: in two cells (of 594) the vector fill says green or orange, the page
shows orange or red. Every count matched, so the parse looked perfect and gave a wrong meaning,
silently. A reader of the page sees the image's colour.

## Decision
- **What the page shows wins.** After the tables are rebuilt, the pages that hold one are rendered
  (LiteParse screenshot, 100 dpi, PNG, read with Pillow) and each mark's colour is read from its
  pixels (the median of the coloured pixels in its box).
  - Agrees with the vector colour (within 45 per channel): nothing to say beyond `render_checked`.
  - Differs and matches another legend colour: the rendered colour is used and `render_override`
    (warn) names the cell.
  - Differs and matches no legend colour, or nothing coloured is visible: `render_disagrees`
    (error) quarantines the table.
- **Image symbols are read from the same pixels.** When the legend defines exactly one glyph, a
  mark with at least 4% dark pixels carries it. This recovers Chubb's "+" (E&O) on 9 cells. With two
  or more legend glyphs nothing is inferred: it would be a guess.
- Without images the vector data is trusted and the report says so (`render_unchecked`). With them,
  an unused legend glyph is information, not a warning.
- `core/chunking/pipeline.py` `read_pdf` is the one entry point. Pillow is the only new
  dependency; it replaces nothing.

## Measured (2026-12-03)
Chubb 594 cells: 2 corrected (checked by eye), 9 E&O flags added, 0 symbols missed.
Travelers 1,888 cells: 0 disagreements on any trusted table.

## Not covered
Raster-only pages (no vector marks) still need OCR or a vision model; a symbol drawn in a colour the
legend does not name is quarantined, not interpreted.
