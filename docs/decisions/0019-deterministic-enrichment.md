# 0019. Deterministic enrichment (Phase D1)

## Decision
Tiers 1 and 2 of docs/05 run first and need no model: `core/enrichment/` reads jurisdictions, an
effective date and class codes from a chunk's own text, and records `{value, method, confidence,
evidence_span}` for each. Every determined value carries the sentence it came from.

**Spec ambiguity, decided by the owner (reading A).** docs/05 says `explicit_exclusion` and
`all_except` both expand only from a verified reference value, while the table in the same document
and the PLAN test say "All states except HI" expands to 50 codes. Decision: a NAMED exclusion
subtracts states from plain geography and needs no reference value; only a set defined by the
reference ("non-monopolistic") needs a verified `private_market`, for the line, for every state in the
universe. One NULL stops the expansion. With no line there is nothing to subtract.

## Rules that follow from "missing a state is safe, inventing one is not"
- Abbreviations are read only against the source's country ("CA" is California or Canada), and an
  abbreviation that is also an ordinary word is read only in a list or straight after a cue word.
- A state in a clause with a negation word is recorded as an exclusion, never an inclusion. A chunk
  that only refuses states is `unknown`.
- "All states except ..." expands only if EVERY item after "except" is read. An unreadable or empty
  exception list stores the expression and an empty array.
- "All states" is the 50 states and DC; "all provinces" is the 10 provinces. A territory enters only
  when the text names it.
- A date is read only after the word "effective" and only when its order is not in doubt.
- A class code always carries its system; none is inferred from another system.
- A chunk that lacks a required value (the citation page, or a mode) is quarantined with the names of
  what is missing. `unknown` is a determined value and is not quarantine.

## Not in D1
Revenue and TIV bands and currency (tier 2), the classifier and the model tier (D2), re-enrichment (D3),
SOP rules (no SOP chunker exists, so that chunk kind is refused rather than waved through), a
`vector_store` writer.

## Also changed
`IncomingChunk` and `insert_chunk` now carry the enrichment columns the ledger already had. The
chunker now records `page_start`, which the citation (invariant 11) needs and nothing stored before.

## Addendum: what five real guides showed (ADR 0021 work)
Running the job on real PDFs found jurisdiction misreads that 550 synthetic tests had not. All were
false inclusions, the unsafe direction. Each is now a test:
- "All products may **not** be available in all states" was stored as 51 states. A negation or hedge in
  the clause now makes it `varies_unspecified`.
- A street address ("New York, NY 10038"), "CT scan", "Advertising & PR" (read as Puerto Rico) and
  "Texas and Washington writing companies" each became a state. A state is now an inclusion only when
  its clause speaks of availability, and every abbreviation needs a list or a cue word.
- Two row notes each listing states for a different line of business were merged into one array. Note
  text is now kept in `provenance.jurisdiction_note_mentions` and not applied to the chunk.
- "Appetite differs in CA, FL & NY" named the states where it DIFFERS; now `varies_unspecified`.

Result on 1,193 real chunks: none is read as a list of specific states. For biBERK and Chubb the lists
live in notes, so the array stays empty (a coverage gap, not an error).
