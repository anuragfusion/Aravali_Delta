# 0026. Document scope: a guide's title applies its states to its chunks

## Decision
A document that names its states in its own title applies them to every chunk of it that says nothing
about states. Hartford's state guides state their states once, in a 40-character title ("Small Business
Appetite Guide - Arizona"); the chunks holding the class lists name none, so before this a state filter
never found them (the state-specific content was unreachable by state).

`core/enrichment/doc_scope.py` finds the scope; `deterministic.enrich` applies it; `run.enrich_all`
finds it among ALL chunks of the document (an unchanged title chunk is not re-enriched, but it still
names the scope of the chunks that are).

**It is narrow on purpose.** Exactly one short chunk (at most 120 characters) on the FIRST page that
names whole states. None, or two that may disagree, or a long chunk, or a title on a later page: no scope,
and the document is left as it was. The five general guides have no such title and are unchanged.

**A chunk with any statement of its own keeps it.** A chunk that varies by state (the footer), refuses
states, names some, or names some only in a note, is not overwritten. An inherited chunk is marked
`mode_inherited`, its provenance says `jurisdiction_inherited` with the title as the evidence span, and
its scope is `expanded`: a person can check the one sentence it rests on.

**A part of a state is not the state.** A state name followed by City/County/Parish/Borough, or by a
parenthetical exclusion, is no longer read as the state: "New York City" and "New York State (excludes
NYC)" claim nothing, and neither do "Kansas City" or "Oklahoma City" (a known false inclusion noted in
docs/verify.md). Inheriting `US-NY` from either New York guide would have said the whole state was covered.
The cost is a gap, not a wrong answer: those two guides, and the classes in them, are `unknown` until a
sub-area exists (docs/verify.md).

## Proof
`tests/golden/test_hartford_states.py` (all 21 real guides) and an end-to-end test through the real job,
database and search: Arizona's class list is found by a US-AZ filter (cited to page 2) and never by a
US-CA filter. Disabling the inheritance makes that test fail.

## Limits
- Metadata for chunks stored BEFORE this was built is not refreshed: an unchanged chunk is not
  re-enriched, so existing documents need the metadata-only re-enrichment (Phase D step 3) or a new revision.
- A title that names states by ABBREVIATION ("MD, VA, WV") is read only if the source's country is known
  (it comes from the carrier), because "CA" is California or Canada. A source with no carrier reads
  abbreviation titles as nothing.
- The Hartford class lists lose their industry structure (a separate gap: structured extraction, Phase D2).
