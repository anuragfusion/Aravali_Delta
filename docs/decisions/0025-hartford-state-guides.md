# 0025. The Hartford's 21 state appetite guides

## What they are
Twenty-one 2-page PDFs, one per state or group of states, listed by the owner (2026-12-03). Page 1 is a
cover (title "Small Business Appetite Guide - Arizona"). Page 2 is **a list of the business classes
Hartford writes**, grouped by industry in two columns: "You know we write these classes" and "You may
not know about these". It is **not** a grid of writes/declines per class: there are no marks, so the
pipeline finds 0 tables and 0 statements in every guide, and the class lists reach the corpus as prose.
The lists really do differ by state (Arizona and California share 24 of 175 distinct phrases), so this is
the state-specific data the five general guides lack. A class that is not listed is **not** declined: the
guide says "see a sample of our appetite", and absence is not a decline.

## How they were obtained
`assets.thehartford.com` (the address the carrier publishes) is fronted by a CDN that resets or ignores
non-browser clients. The same assets are served from Hartford's own origin host, `hig-res.cloudinary.com`,
which answers normally, so `ops/fetch_samples.py` fetches from there. The files are not committed
(`tests/fixtures/samples/` is gitignored) and are pinned by SHA-256 in `tests/golden/samples.json`.

## What the check found
- **Each guide names its states in its own title** ("Appetite Guide - MD, VA, WV"), and enrichment reads
  exactly those from the text: 20 of 21 match the owner's list. The test for this
  (`tests/golden/test_hartford_states.py`) uses `tests/golden/hartford_scope.json` as an oracle only; the
  list is never given to enrichment (invariants 12 and 18).
- **The owner's list says DC for the Maryland/Virginia/West Virginia guide; the document never mentions
  DC.** Not derived. The owner should confirm with Hartford; until then DC is not covered by this guide.
- **The legal footer** ("In Arizona, California, New Hampshire, Texas, and Washington ... Hartford Fire
  Insurance Company") lists states that are not where the classes are written. It is read as
  `varies_unspecified`, never as an inclusion (a test pins it).
- **Citations were wrong for any prose that crossed a page break**: the page-2 class list was cited as page
  1. A prose chunk now never spans a page, so the page it is cited to is the page its text is on.

## Known gaps
1. ~~The class lists carry no state.~~ **Fixed in ADR 0026**: they inherit the title's states, marked
   `mode_inherited` and citing the title.
2. **The class lists lose their structure.** The two-column industry layout interleaves in reading order
   ("Land Surveyors Dental Labs Professional Legal Services ..."), so which industry a class belongs to
   is lost. Each class name is still in a chunk. Structured extraction (a class under an industry, written
   by Hartford in this state) is Phase D2 and the layout is the kind the vision fallback was prototyped for.
3. **New York City vs the rest of New York state**: each covers PART of a state, so ADR 0026 reads neither
   as `US-NY` (they claim nothing: a gap, not a wrong answer). Covering them needs a sub-area field (from the
   document's text) or a location in resolution: undecided.
4. **Alaska and Hawaii** are covered by no Hartford file.
