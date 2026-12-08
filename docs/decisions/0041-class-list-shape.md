# ADR 0041: the class-list shape

Status: **accepted by the owner, 2026-12-08** (rulings read from the pages themselves). Closes known gap 2
of ADR 0025. Builds on ADR 0028 (extraction schema), ADR 0027 (wording table), ADR 0026 (document scope).

## The shape

A matrix rates each class in a cell. A class list has no cells: one sentence on the list page speaks for
every class on it, for every line a sentence on an earlier page names. The Hartford's 21 state guides:

- page 1: "We offer all the following lines for all business classes listed on the next page", over three
  bold headings: Business Owner's Policy (BOP), Workers' Compensation, Business Auto. That is the
  document's `lob_scope`.
- page 2: "Offer our total account solution to all of these business classes", over the list.
- page 2 footer: "Certain coverages vary by state and may not be available to all businesses". A
  condition on every class, not a gap in scope.

## Rulings

1. **A listed class is a `writes` statement**, `acceptable`, not `target`: one list, no gradation, and a
   difference the document does not draw is not invented. "You know we write these" and "You may not
   know about these" are marketing framing; they mean the same and are not two things.
2. **The lines come from page 1** (the document-level `lob_scope`). A line not named there (Umbrella,
   Cyber) gets no row: a gap, never a guess.
3. **Never a decline**: `has_negative_signal: false`, `can_express_decline = false` (no legend). A class
   absent from the list produces nothing.
4. **The condition travels with every row** (`provenance.footnote`). It is kept off the chunk's text, where
   "vary by state" would read as a state hedge and erase the title's states.
5. **The carrier's document is not corrected.** The TX guide prints "Clothing Distributors", "Electrical
   Equipment Distributors" and "Janitorial Supplies Distributors" under both Wholesale and Professional
   Services; every printed entry is stored, all `acceptable`.

   *Correction, 2026-12-08.* This ruling first read "lists ... 'ElectricalEquipmentDistributors' under
   Professional Services", as if the carrier had printed the joined name. It had not: the page prints
   three words set apart by an offset with no space glyph, and the parser ran them together. The owner
   and the author both took it for the carrier's typo, and a test asserted it. The same artifact made
   AL/MS's only "Custom Computer Programming" and nine guides' "Sound & Communication ..." unmatchable.
   Fixed by reading word gaps from glyph advances (ADR 0042); the test now asserts what the page prints.
6. **A printed class code is never stored** (FL's 5-digit codes): it names no system, and naming one
   would be a NAICS or NCCI guess.

## Reading the layout (`core/chunking/class_list.py`, pure, no model)

Reading order interleaves the columns, so each class is rebuilt inside its own column. A class starts at a
bullet (CA, NYC) or a bold printed code (FL); without either, at a line a full line height below the last
(measured: a wrap at 0.87-0.98 line heights, a new class at 1.19-1.30; threshold 1.1).

**Nevada is not read.** Its wrap and its class gap are the same distance (0.98), so where a class ends
cannot be told from the layout. Merged names would be wrong classes; the reader refuses and reports
`class_list_unsegmentable`. Nevada stays a gap until a reader that sees the page (the vision path, ADR
0038) or a human supplies the list.

The list's words, markers and bold headers leave the prose; a note in the list ("* The Hartford has over
100 retail classes") and the footer stay prose. Each class becomes a `table_row` chunk with one cell per
line, so mapping, scope (the title's states, ADR 0026), storage and resolution are the existing ones.

## Migration

`CHUNKER_VERSION` c1 → c2. The 21 guides move by a re-baseline run (ADR 0040), not 21 approvals.
