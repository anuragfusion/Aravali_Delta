# 0046: Where a note applies (proposed, 2026-12-09)

Amends ADR 0028 decision 6 ("a statement with a review reason is written `quarantined`, never live").
Builds on ADR 0043 (conditions) and ADR 0044 (re-derivation).

## Evidence (dev, 2026-12-08, live corpus: 5,274 chunks, 33,692 rows)

- 14,736 rows (44%) sit in a chunk that carries a Row, Class or Table note. 3,903 rows carry a Row or
  Class note in their chunk and none of it reached a condition. 4,391 Chubb rows sit in a chunk whose
  note says "Appetite differs in CA, FL & NY" and none of it reached a condition.
- 17,339 rows carry a `footnote`, from only 5 distinct texts. 16,215 are one footer on every row of a
  guide; 55 are certainly attached to the wrong row; 1,068 are arguable.
- The schema's `ambiguous` scope (ADR 0028) is implemented nowhere in `core/`. The system had no way to
  say "I do not know where this note applies": every attach was a guess and every unstarred note fell.
- 0 rows are `explicit_exclusion`. The enricher READS an exclusion list correctly ("*BOP not available
  in: AK, CA, FL, HI, ..., TX, WA" is on its chunk), writes the chunk's mode `unknown` on purpose (a
  refusal says nothing about where the carrier DOES write), and `scopes()` then dropped the exclusions.

## Decisions (owner rulings, 2026-12-09)

1. **A note is a condition only if it is about this row:** "a condition is what changes this row's
   purchase". A starred cell points at the page's own "*" line, and only when the page has exactly one.
   - The line names no line of business: it is the class's condition on every line (the star is on the
     class label; the document put it there, and we are not cleverer than the document).
   - It names this row's line: that row's condition.
   - It names another line the chunk has a row for: that row carries it, this one does not.
   - It names a line the chunk has no row for (a monoline GL note under BOP/PKG): never a condition on
     BOP. It is an unresolved note with `target_lob`, a real fact about the other line.
   - No "*" line on the page, or several: unresolved (`star_without_note`, `several_star_notes`).
     The table's own notes are no longer what a star points at.
2. **Ambiguous is shown, never dropped, never a condition.** `unresolved_notes` is its own field of the
   fact verdict, beside `conditions`, never mixed into it. A row with an unresolved note stays LIVE:
   the row's own statement is clear and only the note's scope is not. The review reason belongs to the
   NOTE, not to the row. Quarantining the row would hide a carrier from the producer, which is a false
   no that nobody sees; a hidden error is always worse than a shown one. This amends ADR 0028 decision
   6, which attached the review reason to the statement.
3. **A note on every row of a document is a disclaimer, not a condition.** Attach rate 100% over a
   document with at least two classes (`MIN_CLASSES`, a VERIFY value) moves the note to
   `document_disclaimers`, shown once on the answer. It does not tell one row from another, and sixteen
   thousand identical conditions teach a producer to stop reading conditions.
4. **A read exclusion reaches its row.** A row whose own note says it does not apply in some states,
   in a chunk that states no where, is `explicit_exclusion`, `blocked_on_reference`, with those states
   (invariant 2 holds: nothing is expanded). Resolution's existing carve-out then says `not_written`
   for a named state. The chunk's exclusions count for a line only when the chunk's evidence IS that
   line. Against states the chunk does state, the two are not merged: the chunk's states stay and the
   exclusion is an unresolved note (`exclusion_not_applied`).
5. **No carrier is named in this code.** The shape of a note decides, never who printed it
   (`test_note_scope_names_no_carrier`).

## Not in this change

- Row and Class notes (the 25%): step 3, designed on the number this change produces.
- A pending note for a line that has no row, shown when that line is asked (row 11's GL): the note is
  kept with its `target_lob`; surfacing it for a request about GL is step 3.
- `core/enrichment/wording.py` names carriers as dict keys (the owner-confirmed wording table, ADR 0027)
  and one column key; recorded in docs/verify.md, not touched here.

## Guards

`test_a_note_naming_another_line_is_never_this_rows_condition`,
`test_a_star_with_no_star_line_is_ambiguous_never_the_table_notes`,
`test_ambiguous_is_shown_never_dropped` (twice: the note, and the verdict),
`test_a_note_on_every_row_of_a_document_is_a_disclaimer_not_a_condition`,
`test_a_read_exclusion_reaches_the_row_it_is_about`,
`test_an_exclusion_never_overrides_the_states_a_chunk_states`,
`test_a_row_with_a_read_exclusion_says_not_written_in_the_state_it_names`.

## Consequence for a re-enrich (ENRICHMENT_VERSION e3)

Every Hartford row changes (its footer moves from `footnote` to `disclaimers`), so a re-enrich of those
guides halts by ADR 0044's 30% rule. That halt is real, a change of what the rows say, and is to be
explained and approved by a person, never by the run.

## Addendum 2026-12-12: a matrix row's own note (ENRICHMENT_VERSION e4)

A matrix row's note (`Row.note`: "Permanent makeup/tattoos are not eligible.", "WC not eligible: FL, ...")
reached only the chunk text; `Cell.row_note` now carries it (chunk text and CHUNKER_VERSION unchanged).
A class note (`Row.detail`) is not a condition. Evaluated per draft by `note_scope.row_note_scope`;
candidates are only this row chunk's own populated columns, each in two forms: the printed header
(`*` stripped, whitespace collapsed, whole phrase, case-insensitive) and the codes enrichment gives that
column (whole word, case-sensitive).

1. The note names exactly one of the row's columns: a `row_note` condition on that column's lines only.
   Several: every line of the row, kind `row_note_several_lines` (the review flag).
2. Else, `lobs_named(note)` names a line the row has no column for: not a condition; an unresolved
   `note_names_another_line`, as star notes already are. This reuses `LOB_NAMES` only to preserve that
   existing ruling; it is not a new decision, and `LOB_NAMES` decides nothing else here.
3. Else a `row_note` condition on every line of the row.

Outcomes: `column`, `several`, `all_lines`, `another_line`, `marker`, `no_note`. A row note carried by every row of
the document (`disclaimer_texts`, MIN_CLASSES) is a disclaimer. A star note and a row note are separate
fields and neither overwrites the other. Stored in `provenance.conditions`; resolution is unchanged (any
kind is shown, only `partial_jurisdiction` is special), so a row note never changes a verdict
(`test_a_row_note_never_changes_the_verdict`). Re-enrich takes the e4 bump: rows with a row note change.

Addendum 2026-12-12 (owner ruling, before the first release of e4). Step 0: a row note with no letter or
digit (a bare marker such as "+") is a reference to text printed elsewhere and says nothing alone. It is
never a condition: every line of the row carries an unresolved `marker_without_meaning` with the marker as
its text (outcome `marker`), the row-note twin of `star_without_note`. Shown and counted, never dropped.
Same e4: nothing has been released under it yet.

Addendum 2026-12-12 (owner ruling, measurement (b), ENRICHMENT_VERSION e5). A row note that carries an
uppercase acronym that is a prefix (2+ letters) of the initials of one of the row's own column headers, and
that step 1 did not match, carries an unresolved `row_note_unmatched_acronym` (text = the note, target = the
acronym). It is counted after every batch (`row_note_unmatched_acronym` in the batch signals) and it NEVER
changes scope, conditions or appetite. Why initials are not a rule: the evidence is one carrier's documents
(8 rows, one acronym), and a header's initials can equal a state code (a "COMM AUTO" column gives "CA"), so
state and province codes are excluded and a column's own code is not an acronym. It should fall to 0 when
confirmed mappings arrive. Tests: `test_a_row_note_acronym_that_is_a_columns_initials_but_not_matched_is_marked_never_scoped`,
`test_a_state_code_is_never_an_unmatched_acronym`.
