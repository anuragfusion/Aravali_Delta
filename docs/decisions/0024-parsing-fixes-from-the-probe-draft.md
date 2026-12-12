# 0024. Five parsing defects found by drafting the probe questions

Drafting 25 probe questions from the real guides, and checking each fact against the rendered page,
found facts the chunks did not contain and text that was wrong. Each is fixed test-first, and the
questions' evidence is now a regression test (`tests/golden/test_probe_evidence.py`). No recall number was
recorded before these fixes, so none measures lost text.

1. **Repeated text was thrown away (three of the five).** LiteParse emits whole lines as single words,
   and the boilerplate filter drops any line that repeats on 40% or more of pages. That removed biBERK's
   header on all 15 pages ("BOP Available: <the 29 states>", "Edition: August 12, 2021", the key) and
   AmTrust's legend footers ("*Subject to state construction defect guidelines", "This is a small
   sample of total classes"). Each distinct repeated line is now kept ONCE as a chunk (`Repeated page
   text`), cited to the first page it appeared on. It is still left out of every page's own prose, so
   nothing is duplicated. The chunk carries some real furniture (Travelers repeats its navigation menu):
   noise in one chunk was preferred to losing a fact.
2. **A marketing side panel was attached as a row note on almost every row** (AmTrust, Chubb): the
   notes zone ran from the table's edge to the page edge whenever any text sat to the right of the last
   mark column. A real notes column sits UNDER the row rules (biBERK: 256pt of rules beyond the last
   mark, Travelers 304pt); a side panel does not (AmTrust and Chubb: 0 to 4pt). The notes zone now
   requires the rules to run at least 40pt past the last mark column. The panel's text is not lost: it
   is prose of its own (its headline is the chunk's heading).
3. **A cell marked twice (`*/check`, CNA's flooring workers' comp) produced no statement.** The word was
   not exactly one key symbol, so it was not a mark, and nothing flagged the missing cell. A word made
   only of key symbols joined by "/" is now one mark whose meaning reports BOTH legend entries ("Both
   marks are shown: ...") and chooses neither (invariant 17). A symbol that contains a slash ("N/A") is
   matched whole first. CNA now has 272 statements, which is exactly 68 rows x 4 columns: the old 271
   was one short, and the arithmetic is the independent check.

## Consequences
- biBERK's repeated header is now a chunk that enrichment reads as `explicit_inclusion` of the 29 BOP
  states, so a state filter for Texas matches it and one for Oregon does not.
- AmTrust's "Subject to state construction defect guidelines" footer is read as
  `varies_unspecified` (empty array): state rules apply, and which ones is not stated.
- Row chunks for AmTrust and Chubb lose the marketing text: their chunk hashes change, which is a
  re-ingest of those two guides, deliberately.
- The earlier statement that biBERK keeps its state lists only in notes was incomplete: it also prints
  one in the page header, which parsing had been dropping.

## Not fixed
AmTrust's "*BOP not available in: ..." list sits under the Auto Service segment label. Whether it governs
that segment only or the whole program is not decidable from the document; the owner is asking the
carrier. Until then the chunk keeps the text and no scope is applied.

## Addendum 2026-12-12: the notes zone stops at the rules; a header caveat is not also a row note
Chunker c7 to c8. Two defects in item 2's implementation (owner approved the fix).

A. **The zone ran past the rules.** Item 2 says a real notes column sits UNDER the row rules, but
   `_notes_zone`, when title words existed above-right of the table, returned `(lo, max(sep_x, page
   width - 5))`. Measured on Chubb "California: Chubb Small Business Appetite Guide" p1: last mark
   column 514, zone start 528, rules end 578 (50pt, passes `MIN_NOTES_ROOM`), a marketing headline
   above-right, so the zone was 528..930 and the side panel right of the rules became the row note of
   every row. Now a ruled table's zone ends at its rules; it extends to the page edge only when there
   are no rules and a notes title exists. `MIN_NOTES_ROOM` is unchanged.
B. **A header caveat was also row 0's note.** Travelers Select Accounts p7 (rules to 942, a real notes
   column; header "D&O NOTES Northfield E&S offers property and general liability coverage for this
   class of business."): `_header_notes` correctly took the caveat as a Table note, but row 0's note
   band is widened up to the header bottom, so its last line ("for this class of business.") was also
   row 0's "Row note" (80 such notes). The header-note words are now removed from the page words the
   rows read, so the two are disjoint.

Measured on the committed samples (HEAD's matrix.py against the new one): biBERK unchanged (1603
statements, 168 row notes, identical text); Travelers 144 statements change, row notes 1028 to 948,
every change the loss of the trailing "Row note: for this class of business."; the other samples
unchanged. No golden JSON changed. The Chubb 2024 sample shows no change, so the Chubb panel case
above is not reproduced by a committed fixture (a synthetic unit test covers it).
