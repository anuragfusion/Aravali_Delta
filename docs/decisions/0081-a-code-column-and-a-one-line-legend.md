# ADR 0081: a column of codes beside a column of names, and a legend printed on one line (2026-12-14)

> Merge note (2026-12-29): this record was ADR 0061 on the shubham line and is ADR 0081 on the merged line (docs/decisions/RENUMBERED.md). Its code was left out of the merged line, superseded by the insight-ingestion plan; the record is kept as history.


Status: **built on branch `shubham`, 2026-12-14**, after the owner's ruling "yes do all three, SIC in
text only" on the plan. Amends ADR 0079 (a repeated group name) and adds four rows to the ADR 0027
wording table. Tests first. Chunker c15 -> c16.

## Problem

Chubb's Small Business Appetite Guide (December 11, 2023; the SCI portal's `appetiteguide.pdf`, 25
pages, 845 classes, 12 lines each) was read wrongly in four ways. Each was found on the real file and
checked by eye against the rendered pages.

1. **The class was its SIC code.** The table prints "Industry Segment | Marketplace Class Description |
   SIC Code | marks". The row label is the text column nearest the marks, so every class was stored as a
   number ("3721"), and the description ("Advanced Manufacturing - Aeronautical Parts") was not in the
   text at all. Codes repeat (8611 is ten different associations on page 1), so different classes'
   answers were pooled under one name: 356 numeric class names over 3,108 appetite rows.
2. **No verdict was read.** The legend is one line, "● Preferred ● Eligible ○ Limited Eligibility ●
   Ineligible", with about 10 points between a label and the next swatch. A label ran on to the next gap,
   so green meant "Preferred ● Eligible ○ Limited Eligibility ● Ineligible". Every row was `unknown`
   and every row text was wrong.
3. **Red meant two things.** "Limited Eligibility" is a red RING (Wingdings 2 ``) and
   "Ineligible" a red DOT (Wingdings `●`). The table's marks are a third glyph (Wingdings 2 ``) in
   three colours. The reader kept the first red swatch it sorted to, by a fraction of a point: right by
   luck, and a silent pick between two meanings.
4. **Pages 2 and 7 were quarantined**, because one row each prints two codes in brackets ("(5075;
   1711)"), wider than the column, so that row had no label. Pages 2 to 25 also took the header row as
   their caption ("SIC Code Chubb BOP Fiduciary EPL").

## Decision

1. **A code column** (`core/chunking/rows.py` `code_column`, `label_column`). When every row's
   right-most word before the marks that reaches into the label column is a code (a number of 2 to 6
   digits, optionally with a suffix, or several in brackets), and the next text column to its left has
   its own header cell on the column headers' line, that column is the class. The code stays in the
   row's text under its own header ("SIC Code 3721"), never in the class name or the chunk's identity
   (owner: "SIC in text only"; `class_code` stays NULL, ADR 0029). The name cell holds only the name, so
   a name wrapped onto a second line is one name, not a name and a "Class note". Fail-safe, the table is
   read exactly as before: any such word that is not a code, codes in fewer than 40% of the rows, or no
   header cell over the names. The code pattern is a `VERIFY` (one guide).
2. **A repeated group name** (`segments._starts`, amends ADR 0079). A headed segment column that prints
   its group's name on every row ("Clubs/Associations" x 22) is read as groups: the same name on the
   following rows is the same group. ADR 0079's fail-safe stays: names must still group rows (2 rows
   per name on average); a column of different names on every row is still not a segment column.
3. **A label ends at the next swatch** (`legend._line_after`). On a legend's line, a label stops at a
   word that is a lone symbol or at a swatch drawn between two words, as well as at a gap.
4. **Two swatches of one colour** (`legend._by_colour`, `render.read_fills`, `PageImage.hollow_at`). Both
   are kept. A mark of that colour is matched by its FILL, read from the rendered page (ADR 0016: what
   the page shows wins): in the middle third of the colour's own extent, a ring shows the background
   (at most `ring_centre_max` = 0.2 coloured) and a dot the colour (at least `dot_centre_min` = 0.6). The
   legend's swatches are read the same way on the legend's page, which is now rendered too. Without the
   page, with a fill between the two thresholds, or when the swatches look alike, the mark has no
   meaning and the table is quarantined (`colour_without_meaning`): never the first swatch's meaning.
   Only colours that two swatches share are read this way. The two thresholds are layout parameters
   pinned to c16 (ADR 0071).
5. **The caption** (`matrix._caption`, `document._carry`). A word that already has a role (a column's
   header cell) is never the caption. A page whose columns line up with the previous page's and which
   has no title of its own keeps the table's title (finding `caption_carried`), as a page with no header
   keeps the header.
6. **The words** (`core/enrichment/wording.py`, `seeds/level_words.csv`, ADR 0027 table). Owner ruling
   2026-12-14, mirroring AmTrust's confirmed readings:

   | Chubb's word | Level | Confidence |
   |---|---|---|
   | Preferred | `target` | 0.9 |
   | Eligible | `acceptable` | 0.7 |
   | Limited Eligibility | `restricted` | 0.7 |
   | Ineligible | `declined` | 0.9 |

## Evidence

The real file, sha256 `da65e1bc...3e46` (the live document's raw hash on dev), pinned in
`tests/golden/samples.json` as `chubb-sci-small-business-appetite-guide-2023.pdf`. Rendered and compared
by eye on 2026-12-14: the legend strip (green dot, yellow dot, red ring, red dot); page 1 rows 1 and 2
and page 2 rows 1 to 8, every cell. Every one of the table's 10,140 marks is a filled dot: no cell is
"Limited Eligibility". Tests: `tests/unit/test_legend_line.py` (6), `tests/unit/test_code_column.py`
(8), `tests/unit/test_segments.py` (1 new), `tests/unit/test_tables.py` (3 new),
`tests/unit/test_appetite_rows.py` (1 new), `tests/golden/test_chubb_sic_guide.py` (6).

## Result

The guide: 25 of 25 pages read (pages 2 and 7 were quarantined); 845 rows, each a named class with its
segment and SIC code; 10,140 statements: Preferred 6,269, Eligible 863, Ineligible 3,008. Row text:
"Small Business Appetite Guide - Advanced Tech Manufacturing - Advanced Manufacturing - Aeronautical
Parts - SIC Code 3721 - Chubb BOP: Ineligible." Every other golden guide is unchanged.

Corpus dry run (`ops.dry_rebaseline`, all 110 live sources, no model, the worker's setting
`STRUCTURE_READING_ENABLED=true`), compared with the same run on a checkout of c15: one source differs,
this guide. Its 843 model-reading chunks are kept; 870 rule-reader chunks are new (845 rows and 25
table summaries), 25 replaced and 800 retired (the rows keyed by SIC code, and pages 2 and 7's two
"unreadable table" entries); appetite rows 3,108 -> 3,380 (845 classes x the 4 mapped lines; before,
pages 2 and 7 gave none). The replace share is over 30%, which an explicit re-baseline of unchanged
bytes under a new parser version is exempt from (invariant 3); nothing would halt. Every other source
is identical to c15.

Applied to dev 2026-12-14: run `01a274e2-4d58-70b4-b9f5-bc0a6c38af1e` ok (the first two tries timed out
embedding: Ollama took 54-80 s per batch of 64 of these 12-column rows against the 60 s call timeout;
the run went through with `EMBED_BATCH_SIZE=16` on the worker for that run only). 895 c16 chunks live
and embedded, the 843 model-reading chunks kept; 3,380 appetite rows (target 2,383, acceptable 483,
declined 514; "Advanced Manufacturing - Aeronautical Parts": Crime target, WC acceptable, Umbrella and
Auto declined, as printed); `can_express_decline` TRUE. The 800 old chunks (with their 3,108 `unknown`
rows) are absent once and stay live until a confirming crawl at c16 at least 6 hours later
(invariant 3); that crawl retires 31.5% of the source, so it halts for a person's release.

Retrieval on dev, before and after (`ops.retrieval_eval`, the 800 old chunks still live): with the
carrier filter (modes carrier, state, state+unstated) every split is identical. With no filter at all
(`open`): dev R@1 43.5 -> 44.6, R@5 69.6 -> 67.9; holdout R@1 42.9 -> 40.7, R@5 73.5 -> 68.9; drafted
development R@1 25.8 -> 22.5, R@5 45.0 unchanged; validation R@1 43.9 -> 38.6, R@5 79.0 -> 77.2; sealed
R@5 87.0 -> 78.3 (2 of 23). Repeated on the same data: all 369 ranks identical, so this is not noise.
Of the places now above a lost answer, 26 of 115 are this guide's new rows and none its old ones; the
rest are other carriers' chunks moved by the fusion (a new row high in the lexical list moves every chunk
below it). The guide's 845 rows now carry real class names, so a question naming no carrier finds them:
in `open` mode a Chubb row about the same class can outrank the one carrier the question was written
from. Not tuned (the held-back splits are never tuned on); to be re-measured after the release.

## Not decided

- **Eight of the guide's twelve columns named no known line** in the ADR 0027 column table, so they made
  no appetite row: "Chubb BOP", "Fiduciary", "EPL", "D&O", "DigiTech", "CyberERM", "ProERM" and
  "Business Owner Accident (BOA)". Only Crime, Workers' Compensation, Umbrella and Auto did. Owner rulings
  2026-12-14 (enrichment e7, ADR 0027 addendum): "Chubb BOP" `BOP`, "Fiduciary" `FIDUCIARY`, "EPL" `EPLI`,
  "D&O" `DO`; CyberERM, DigiTech, ProERM and BOA deliberately not mapped (product fit, and a cyber
  "Ineligible" that DigiTech covers for 44 technology classes).
- Whether the SIC code should also fill `appetite_rows.class_code` (ADR 0029 reserves the class-code
  filter): the owner chose text only for now.
