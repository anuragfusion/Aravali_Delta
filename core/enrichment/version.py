"""The enrichment code a chunk was enriched by (ADR 0044). Recorded on every chunk and every run.

Bump ENRICHMENT_VERSION whenever enrichment output changes for the same chunks: a jurisdiction rule, a
condition, an appetite mapping, a classifier prompt. A chunk written under another version is what an
operator's re-enrich takes up; without the bump, the fix reaches new documents only, and silently.
Read it as `version.ENRICHMENT_VERSION` at call time, never copied at import.
"""

# e1: the first recorded version (conditions and partial jurisdictions, ADR 0043)
# e2: a partial title chunk states its own partial scope instead of staying unknown (ADR 0043)
# e3: a star's note is the page's own "*" line and only for the row it is about; a note on every row of
#     a document is a disclaimer; an unresolved note is kept apart; a read exclusion reaches its row (ADR 0046)
# e4: a matrix row's own note is a `row_note` condition on the lines it is about, an unresolved note when
#     it names a line the row has no column for, a disclaimer when every row carries it (ADR 0046 addendum)
# e5: a row note's acronym that is a column header's initials, unmatched by step 1, is marked
#     `row_note_unmatched_acronym` (a count, never scope; ADR 0046 addendum)
# e6: a negation right after a list of states refuses the list, as one before it does (docs/verify.md;
#     shubham e4, renumbered at the merge)
# e7: a guide whose own line says "Available in all 50 states" gives that territory to its silent chunks
#     when no title names states (ADR 0052 decision 5; shubham e5, renumbered at the merge)
# e8: a licence is not appetite ("licensed"/"admitted" are not availability; an "all states" phrase in a
#     licence-only clause sets nothing), a bare "nationwide" needs availability or an exception in its
#     clause, and "out of appetite" is not availability (ADR 0057) (shubham e6, renumbered at the merge)
ENRICHMENT_VERSION = "e8"
