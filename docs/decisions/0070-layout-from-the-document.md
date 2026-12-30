# ADR 0070: prose layout is measured from each document, in core/parsing (2026-12-11)

> Merge note (2026-12-29): this record was ADR 0050 on the shubham line and is ADR 0070 on the merged line (docs/decisions/RENUMBERED.md). Its code was left out of the merged line, superseded by the insight-ingestion plan; the record is kept as history.


Status: **accepted on branch `shubham`, 2026-12-11; final when merged to main.** Decides parser plan
D6 (where the layout code lives) and D2 (label lines). Builds on ADR 0015 (PDF parsing), ADR 0042
(word gaps from glyph advances) and ADR 0048 (shape record). Parameters: ADR 0071.

## Why

The PDF library is not where text is lost. On the 106 live documents LiteParse returns the words an
independent extractor finds (median recall 1.000, 105 of 106 at 95% or better). The rules in
`core/chunking` lose them. The reading report (`ops/reading_report.py`, chunker c7) accounts for
24,286 runs: 743 reach no chunk for no recorded reason, and 378 of those are heading-size or label
lines. Measured on the same documents:

| Rule today | Lost on c7 |
|---|---|
| Two heading lines stacked: the first is dropped (`_BODY`, then in `chunk.py`, now in `core/parsing/prose.py`) | 372 lines in 95 documents |
| Side-by-side columns grouped into one line (3.0 pt line grouping) | 496 lines in 78 documents |
| Text on 40% of pages treated as page furniture (`BOILERPLATE_SHARE`) | 6,341 runs in 15 documents |
| Rotated text skipped by prose | 127 runs in 13 documents |

The thresholds are fixed distances or ratios tuned on the guides seen so far (3.0 pt, 0.6 of a line,
1.25 times body height, 40% of pages). A guide with other type sizes or spacing breaks them without
a sign. LiteParse's reported font size cannot replace them: on the stored guides sampled, almost
every character reports 1.0 pt. The height of each run's box, which LiteParse reports and the
chunker already uses, does give the visual size (a guide's title measures 40 to 90 points, its body 9
to 12); bold, font family and colour are usable as they are.

## Decisions

1. **LiteParse stays the source of words and positions** (2026-12-11). An AI reader is a fallback for
   pages the rules are measured to fail on, on the readers' track; it is not part of this ADR.

2. **A document profile is measured from each document.** For every document: the body style (the
   style with the most characters, a style being box height, bold, font family and colour), the
   usual gap between body lines, column gutters from the whitespace, and the top and bottom margin
   bands. Pure and deterministic: the same bytes give the same profile and the same chunks, so
   hashes, halts and goldens keep working.

3. **The profile and the prose layout rules built on it live in `core/parsing/`.** CLAUDE.md gives
   that package "PDF, HTML, docx → structured blocks with structural paths", and it already holds
   `core/parsing/html.py`. `core/chunking/` (26 files, past the dozen CLAUDE.md treats as a warning)
   does not grow. The table, legend and class-list readers stay where they are. `core/chunking` may
   import `core/parsing`; `core/parsing` never imports `core/chunking`.

4. **A label line is content, decided by structure** (D2). A line whose first span is styled
   differently from the rest, or ends in a colon, with body-style text after it on the same
   baseline, is a label with its value. It is never a heading and its text stays in the chunk. A
   column of short labels with values aligned beside it is kept as pairs. No keyword list, so it
   reads any language.
   *Built so far (chunker c10, 2026-12-11): the colon case only.* A heading-size label ending in a
   colon with its value on the baseline is text. A label without a colon beside its first item
   ("NOT IN SCOPE" beside a class) still heads its list: measured, the wider rule turns 143 lines in
   43 documents into text, including the level headings ("TARGET CLASSES", "LIMITED APPETITE",
   "NOT IN SCOPE") that the c7 split and the sections reader rely on. Whether to go further is for
   both tracks to decide (parser plan D9).

5. **Measure first, then switch one rule at a time.** The profile is first only measured and
   reported beside today's fixed constants, with no output change. Rules then move to it one per
   change, headings and labels first: consecutive lines in one heading style form one heading
   instead of dropping the first, and a heading with no body under it stays as text. Each change
   ships with the reading report, the dry run, the fact check and the review pack
   (`ops/reading_report.py`, `ops/dry_rebaseline.py`, `ops/fact_check.py`, `ops/review_pack.py`).

6. **Page furniture is decided by where repeated text sits** (parser plan F5, chunker c12,
   2026-12-11). Text on 40% of pages (`BOILERPLATE_SHARE`, unchanged) used to be dropped wherever it
   sat: of the 1,401 runs it dropped on c11, 1,163 were in the page body, cutting repeated sentences
   (QBE's opening paragraph), heading words ("Your E&S Property Contacts" read "Your Contacts") and
   table cells out of their pages. Furniture is now the repeated text in a page's top and bottom
   margins: whole lines peeled from each edge while every run on them repeats, a run with no letter
   counting as repeated and numbers masked, so "Page 7 of 25" does not stop the peel
   (`core/parsing/furniture.py`). No new parameter. One exception keeps the old rule: on a line that
   carries a repeated mark (a lone character, or a run with no letter or digit) the repeated runs stay
   out. Such a line is a grid row whose marks prose cannot read, because their meaning is a colour or
   a column (Penn National colours its bullets green and orange, AmTrust its squares green, yellow
   and red); left alone, "NA" would read as the whole row's answer. Reading those grids as tables is
   for the table readers, not prose; which track takes them is open (parser plan D9). The table
   coverage check still uses the repeated text as before.

7. **Slanted type reported as a rotation is read as a level line** (parser plan F6, chunker c13,
   2026-12-11). LiteParse reports the slant of italic type as a rotation: Berkshire's four pollution
   guides set their opening paragraph in italics reported at 10 degrees (rendered and checked on the
   Casualty Pollution guide), and prose skipped it as rotated text. A run truly turned by an angle
   under 45 degrees always has a box taller than its width times tan(angle); a run reported under
   45 degrees whose box is at most half that tall is a level line, and prose reads it
   (`is_level` in `core/parsing/prose.py`, two layout parameters, ADR 0071). Truly turned text stays
   out: Chubb's column headers at 46 degrees, form numbers at -90 in the page edge, Penn National's
   upside-down back cover at -180. A short slanted word cannot be told from a turn and stays out, as
   before. The table, legend, mark and segment readers and the profile still take only text at 0
   degrees; nothing in the corpus needs more.

## Guards

Every change that moves chunk output must hold, on all 106 live documents: zero table-row and
class-list hash changes from a prose rule; the title scope identical (20 documents have one today,
the same under c3 and c7); no `rows_vanished` halt and no `rows_dropped` flag; every new state tag
listed and reviewed; golden diffs approved. The title scope is the sharpest: joining a state line with
"Discover the full extent of our appetite." would remove the states from a whole Hartford guide,
because "appetite" is an availability cue.

## Consequences

- Chunk output changes when a rule switches: `CHUNKER_VERSION` is bumped and the sources are
  re-baselined (ADR 0040). Old chunks stay live beside new ones until spaced crawls confirm their
  absence; over 30% of a source, that needs a second release.
- A few constants remain, as ratios rather than points. Where they live is ADR 0071.

## Planned, not built

| What | Built by |
|---|---|
| The profile, measured and reported only | parser plan PR 4 (built, `core/parsing/profile.py`) |
| Stacked heading lines join into one heading | parser plan F3a (built, chunker c8) |
| A long stack of body text set large becomes text, not a heading | parser plan F3b (built, chunker c9) |
| Label lines, colon-ended (decision 4) | parser plan F3c (built, chunker c10) |
| Two columns of paragraphs read left column first; heading-size and full-width lines end a region; label forms are not split | parser plan F4 (built, chunker c11; one gutter per region, so three columns are not yet read) |
| Two columns whose baselines do not line up (every line holds one column) count as columns too: one-sided lines side by side across the gutter are the evidence, with F4's paragraph guard | parser plan F4b (built, chunker c14, from the answer-accuracy test) |
| Page furniture only in the margins or beside a repeated mark (decision 6) | parser plan F5 (built, chunker c12) |
| Slanted type reported as a small rotation read as a level line (decision 7) | parser plan F6 (built, chunker c13) |

**Tried and rejected: the heading threshold from the profile** (F3c simulation, 2026-12-11). With
the document's body height in place of each page's median line, 1,636 body lines became headings in
58 documents, unaccounted runs rose from 325 to 1,350 and 13 more sources would vanish-halt. The
profile's body style is the style with the most characters, often table or list text, so ordinary
prose reads as large beside it. The per-page median, measured from that page's own prose lines, is
already relative to the document and stays. The profile remains measured and reported.

Not decided here: whether the words of the three text tables may go live (parser plan D1, an
amendment to ADR 0015).
