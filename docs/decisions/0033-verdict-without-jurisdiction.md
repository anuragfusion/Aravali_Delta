# ADR 0033: a verdict without a jurisdiction is shown, qualified

Status: owner-approved 2026-12-07 (plan and two defaults confirmed). Tests first, built.

## Problem

CNA's guide says "products may not be available in all states", so its rows are mode `varies_unspecified`
with no states, correctly (invariant 2). Every state query then answered `scope_unresolved` for every
line: the guide's class and line answer ("Dental offices, BOP: target") was thrown away because its
jurisdiction was unknown. The fix is in resolution, not enrichment: enrichment was right.

## Decision

1. The verdict (class and line) and its jurisdiction qualification are two things. `FactVerdict` gains
   `jurisdiction_status`: `confirmed`, `not_established`, or None (no verdict to qualify). Fact axis only;
   the recommendation reads it and does not copy it.
2. Precedence: a statement from a guide naming no states is used only when no state-confirmed statement
   speaks for the subject. Any confirmed statement wins, including a decline. A confirmed row for another
   state does not confirm this one.
3. It is not a gap. `find_gap` returns None when such a row has a value; `unknown` stays no information.
4. Multi-state: the matrix label gets `_unconfirmed`; the state is under `unconfirmed`, never in
   `writes_in` or the intersection. A carrier "in 3 of your 5 states" means three confirmed ones.
5. API: `fact.jurisdiction_status` and `fact.jurisdiction_reason` (`guide_names_no_states`), `lines[].unconfirmed`.
   The wording shown to the producer ("Guide doesn't state states; confirm Texas with CNA") is the
   caller's; the API gives the codes. Not a footnote: it is a field of the verdict.
6. Invariant 2 intact: no chunk is returned for an unknown scope; the state filter is unchanged.
7. "all states except ..." rows (excluded states named) stay with `carve_outs`; not used here.

## Amended 2026-12-08: only where "all states" reaches

Decision 1 met docs/05 ("All states does not mean all 56 rows") and answered a territory: holdout Part A
row 25 asked for roofing, GL, in Guam, and a roofing row from a guide naming no states came back
`writes_unconfirmed`. The guide never named Guam. Owner ruling: a guide naming no states gives a
qualified verdict only where expansion reaches, `kind IN ('state','district')` (provinces in Canada);
in a territory it is no answer, and its chunk is cited by the `scope_unresolved` gap. The bundle
carries that set (`Bundle.reach`, from `Reference.universe`); an empty set answers nowhere. Texas,
the CNA case, is unchanged. `core/resolution/jurisdiction.within_reach`, tests `test_reach.py`.

## Not decided

- Whether CNA writes this guide in all states (verify.md): the system does not wait for it.
- `scope_resolution = blocked_on_reference` rows with no exclusion list also fall here; the qualifier
  ("names no states") is slightly off for them. Distinguish if it matters.
- An SOP `do_not_submit` over an unconfirmed "writes" no longer appears under `conflicts`
  (`_WRITES` excludes `_unconfirmed`), by design for now.

## Addendum 2026-12-12 (owner ruling): citations carry text

Why: in the 2026-12-12 probe 9 of 25 dev questions returned `chunks=0`. The `_unconfirmed` verdict had a
citation but the caller had no text to quote, because the search never returns a chunk of unknown
jurisdiction (invariant 2).

Changed: `resolution.citations[].text` holds the chunk's printed text for a statement source (live chunk);
null for a retired chunk.

Not changed: the search filter and invariant 2 (that chunk still never enters `chunks`). Gap evidence stays
ids only, with `text` null, since it can list hundreds of chunks.

`include_global`: the text is present whatever it says (option a); it still shortens the chunk list only.

## Amended 2026-12-17 by ADR 0059

Decision 6 stands for `chunks`. Text of unknown state may now be returned in a separate, labelled list,
`unconfirmed_chunks`, when the caller asks for it.
