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
