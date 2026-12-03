# 0015: Parsing digital PDFs without losing table structure

Status: accepted (Phase C). Based on three real guides (Travelers, Chubb, Nationwide), read on
2026-12-03.

## What the guides taught us
- Appetite in two of three is a **symbol, not text**: coloured squares (Chubb) or icons (Travelers),
  with the meaning in a legend. A text-only extractor returns empty cells, and LiteParse's Markdown
  drops the icons and runs the rows together. Nationwide is prose and lists in HTML (not this ADR).
- Headers can be rotated (Chubb, about 45 degrees); one icon is several shapes; a hollow ring is a
  white fill with a coloured outline; one table runs over three pages with a "(continued)" caption.

## Decision
- **LiteParse (`liteparse==2.21.5`, Apache-2.0, local) is the extractor for digital PDFs**, used
  only through `core/chunking/parse.py` into our own `ParsedDocument`, so it can be replaced. We use
  its text items and vector shapes with positions, never its Markdown. OCR is off. A parser
  upgrade changes every hash, so it is pinned and the goldens show the diff.
- **Geometry is kept all the way through.** Tables are rebuilt from where marks, labels and headers
  sit, not from a table detector (which read a navigation sidebar as a table).
- **A colour means only what that document's legend says.** The legend is found by swatch plus
  label; if none exists the matrix is quarantined. A legend from an earlier page is used when a page
  has none. A blank cell yields no statement: it is not a decline (invariant 17).
- **Reconciliation checks** (`core/chunking/checks.py`) decide whether to trust a table: every mark
  accounted for, every colour in the legend, every row labelled, every column headed, no two marks
  in a cell, every legend glyph used, text coverage. An `error` quarantines the table, which is
  stored as one quarantined chunk and indexes nothing. Warnings and a parse report say what is left.
- **One chunk per row** holding one statement per populated cell (reconciles docs/04 "one chunk per
  row" with PLAN C "a statement per populated cell"), plus one summary chunk per table. The
  table's caveats ("Appetite differs in CA, FL & NY") are written once into each row chunk. The
  stable path is the section name plus the row's own label, with "(continued)" removed, so a row
  that moves page keeps its identity. The parser sets no jurisdiction and no authority: the caller
  names the authority, Phase D decides the jurisdiction mode.

## Known limits (reported by the checks, not hidden)
- Chubb draws its in-cell "+" (E&O) as an image: no statement carries it, and the parse warns
  (`legend_glyph_unused`).
- Scanned or image-only pages have no text: warned (`page_without_text`), not read.
- A table of fewer than four marks is not detected as a table: reported (`marks_without_table`).
- Prose from multi-column brochure layouts is mixed; it is low trust until reviewed.
- Third-party guides are not committed: `ops/fetch_samples.py` fetches them against pinned
  SHA-256s; the golden tests skip when they are absent.
