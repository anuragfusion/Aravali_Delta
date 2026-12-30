# ADR 0085: a legend printed as coloured bullets, a one-line key beside it, and a cell that prints more than its mark (2026-12-16)

> Merge note (2026-12-29): this record was ADR 0065 on the shubham line and is ADR 0085 on the merged line (docs/decisions/RENUMBERED.md). Its code was left out of the merged line, superseded by the insight-ingestion plan; the record is kept as history.


Status: **built on branch `shubham`, 2026-12-16**, after the owner's rulings ("go with your
recommendations, start the build"). Step 2 of ADR 0084's order of work: facts for the grids that have
none, Penn National first. Tests first. Chunker c16 -> c17. Adds four rows to the wording table (ADR 0027)
and one line column.

## Problem

Penn National's Commercial Lines eligible class guide (80 pages; 54 pages of an "Eligible
Classifications" grid, 868 classes, five lines each) gave no appetite fact: every page was recorded as
read by no reader (ADR 0048), 0 of 110 guides' facts were Penn's. Read by eye on the rendered pages:

- The grid: `Class Description | GL Class | GL | BOP | Prop | Auto | WC`, one GL class code per row,
  ruled between rows. Each cell holds a bullet on a coloured cell, or "NA".
- The legend, bottom right of the odd pages, in the guide's words: a green bullet "Target classes with
  minimal or no underwriting referral needed"; an amber bullet "Additional underwriting information
  required to determine eligibility"; a white bullet on a red cell "Not a desirable class"; and "N/A: Not
  Available for line of business indicated". Page 3: "Classes are grouped into three categories:
  eligible and targeted (our most preferred classes), eligible with underwriting review, and not eligible
  for a specific line of business."

The reader missed it five ways: the bullet (U+2022) is punctuation, not a symbol (`is_symbol_char`); its
green (949f75) spreads 42 across its channels, under the mark floor of 48 (`MIN_CHROMA`); the "not
desirable" bullet is white; the key line is one line, and a text key needed two; the key says "N/A" and
the cells say "NA". Two cells print "NA" over "BOP" (pages 42 and 52).

## Decision

1. **A bullet key.** Lines that each start with a bullet and carry its label, two or more together, every
   one in its own colour, are a legend: each colour means its label (`legend.discover_bullet_key`). A
   bulleted list is one colour, so it is never a key. Only "•" (U+2022) is a bullet: seen on one guide.
2. **A bullet in one of the key's colours is a mark**, in that colour, however grey or white
   (`marks.bullet_marks`). A bullet in any other colour, or beside a legend with no bullet key, is not.
   The mark floor stays for every other mark: it is the key that gives a grey its meaning here.
3. **Beside a key of symbols or bullets, coloured shapes are not marks**: the cell fills, the logo and
   the swatch boxes (ADR 0017's rule for a symbol key, now also for a bullet key; reported as
   `ignored_marks`).
4. **The render check of a keyed bullet**: its own colour must show in its box on the rendered page
   (`PageImage.has_colour`). The chroma test of every other mark cannot see a grey or white mark.
5. **One key line counts beside a legend.** "N/A: Not Available for line of business indicated" (one to
   three capitals, slashes allowed, a colon, a label) is a key entry; on its own a text key still needs
   two lines, beside a legend's block one is enough.
6. **"NA" in a cell is the key's "N/A"** (owner ruling 2026-12-16): a key symbol written with slashes
   matches the same letters without them, and only when exactly one key symbol does (`marks.key_symbol`).
7. **A cell that prints a word beside its mark is not read** (owner ruling): the word may change the
   mark's meaning and no key says how. The cell stays placed (the mark accounting is unchanged), gives no
   statement, and its printed words go into the row's note ("BOP: NA BOP"), so search still finds them
   (`core/chunking/cell_text.py`, finding `cell_text_unread`). A glyph sitting on a mark is a modifier, as
   before.
8. **In a ruled table, rows that share one band and no column are one row** (`rows.merge_ruled`): the
   "NA" over "BOP" sits above its row's centre and formed a row of its own, with no label, so the rules
   were dropped and the page was quarantined.
9. **Lines** (owner rulings): the "GL" column is GL (`wording.LOBS`); "Prop" stays unmapped, so its
   marks give no appetite row (an appetite row needs a line) and stay in the chunk text, like Chubb's
   unmapped columns (ADR 0081).
10. **Levels** (owner ruling, `wording.LEVELS` and `seeds/level_words.csv`, kept equal): "Target classes with minimal or no underwriting
    referral needed" target; "Additional underwriting information required to determine eligibility"
    restricted; "Not a desirable class" declined; "Not Available for line of business indicated" declined.

## Measured

- The trial (scratch, 2026-12-16; rules fixed first, four bugs of the trial reader fixed before its audit):
  4,340 of 4,340 cells read; 240 of 240 right on three pages drawn at random (8, 17, 32), compared with
  the rendered page; the verdict test (ADR 0080), once, on Penn National's 131 validation facts: 0 wrong,
  73 correct, 0 missing, 58 "differs", all of them NA cells whose truth is the key's words (ruling 6).
- The built code (golden test `tests/golden/test_penn_national_classes.py`, the real file): 54 tables, 868
  rows each with its class and code, 4,338 statements (3,140 target, 498 additional review, 112 not
  desirable, 588 not available), the two "NA BOP" cells unread, 0 tables quarantined. Every cell of
  pages 8, 17, 23, 32, 42 and 52 checked by eye is as read.
- The rows the built pipeline drafts (parse, chunk, enrich; nothing written): 3,470 (868 classes x GL,
  BOP, Auto and WC, less the two unread BOP cells; Prop's 868 cells skipped as a column with no line),
  none `unknown`. The verdict test on them, Penn National's 131 validation facts: 0 wrong, 119 correct,
  12 `line_unmatched` (facts on the Prop column, which has no line by ruling 9), 0 missing.
- The dry re-baseline of all 110 live guides (`ops/dry_rebaseline`, cached readings, no model): only
  Penn National changes (1,079 chunks kept, 978 new, 56 absent, rows 0 to 3,470), 0 halts. Two QBE
  grids changed in a first build (a merge below a table's last rule, and unread cells on a quarantined
  table); both were fixed before this run and those guides are now identical to c16.

## Consequences

- Chunk output changes for Penn National's guide: c17, and the source is re-baselined (ADR 0040) when the
  owner says so; the 30% halt applies.
- Page readings (ADR 0074) keep their chunks on these pages: the facts come from the table rows, the
  readings' restatements stay, and are counted by ADR 0084's report.

## Rejected

- **Lower `MIN_CHROMA`** so the green counts everywhere: greys would become marks in every guide. The
  key's own colour is the evidence; a floor is not.
- **Read the red cell instead of the white bullet**: each colour's cells are one combined path whose box
  covers the table, so the shapes cannot say which colour is under a point; the bullet matches the key's
  own white bullet.
- **Read "NA BOP" as "NA"**: a guess about a word no key defines (ruling 7).

## Addendum, 2026-12-16: the title is not a group heading (chunker c18)

Owner ruling 2026-12-16 ("go with your recommendations, fix the Eligible section first"), after the c17
dev re-baseline and re-measure.

**Problem.** On the even pages, the guide prints its title "Eligible Classifications" (bold, 26 pt) above
the column headers, its first word where the class names start. The group-heading reader
(`matrix._sections`: bold words at the label column's left edge that no row took) had no upper bound, so it
read "Eligible" as a group heading of every row on the page, and the caption became "Classifications".
440 of 868 rows read "Classifications - Eligible - <class>", including classes marked "Not a desirable
class"; the odd pages, which print no title, carried "Classifications" and no group. The levels were
right (they come from the marks); the chunk text and the console's segment were not.

**Decision.** A group heading lies below the column headers. When a table has column headers, a bold line
above them is never a group heading; it stays free for the caption, so the whole title is the caption
("Eligible Classifications") and the odd pages carry it. A table without column headers is read as
before. Chunker c17 -> c18; no layout parameter changes (`test_layout_params` pins c18 to c17's hash).

**Tests.** `tests/unit/test_text_tables.py::test_a_bold_title_above_the_column_headers_is_the_caption_not_a_group_heading`
(a bold title starting at the label column, with a real group heading below the headers kept);
`tests/golden/test_penn_national_classes.py::test_the_title_is_the_caption_of_every_page_and_no_row_has_a_group`
(54 tables, one caption, no row with a group). Both failed before the change. Full suite 2,680 passed,
47 skipped; every golden guide unchanged.

**Measured.** The dry re-baseline of all 110 live guides (cached readings, no model): only Penn National
changes: 922 grid chunks new (54 tables, 868 rows, now "Eligible Classifications - <class> - ..."), 1,135
kept, 0 replaced, rows 3,470 -> 3,470; the re-baseline does not halt. Because the caption is part of each
chunk's path, the 922 c17 chunks cannot be linked as replaced: they become absent beside the 56 c14 chunks
already absent, and the confirming crawl will propose retiring 978 of the source's chunks, over 30%: it
halts for a person's release (`confirm_over_30pct`). Until then the c17 and c18 copies of the grid are
both live on dev.
