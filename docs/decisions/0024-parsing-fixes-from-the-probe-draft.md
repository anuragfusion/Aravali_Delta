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
