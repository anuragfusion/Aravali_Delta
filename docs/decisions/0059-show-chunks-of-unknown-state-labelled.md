# ADR 0059: show guide text of unknown state, in its own labelled list

Date: 2026-12-17. Status: **owner-approved 2026-12-17, built, off by default.** Tests first.
Changes ADR 0033 decision 6 and its 2026-12-12 addendum: `chunks` still never holds such text, and a
separate list may.

## Problem

The search leaves out every chunk whose guide names no state (`core/db/repositories/search.py`, the
`jurisdiction_mode <> ALL(:blind)` filter). Most US carrier guides name none. So the limits, conditions
and submission rules an agency asks about are stored and never returned.

Measured 2026-12-17, 15 detailed agency-style questions, 31 facts found in our own guides:

| Search | Facts returned |
|---|---|
| Live rule today | 3 of 31 |
| Same search, state filter off, 10 chunks | 20 of 31 |
| Filter off, 40 chunks, at most 10 whose verdict is already in SQL | 28 of 31 |

28 of the 31 facts are in guides that name no state. The questions were written by Claude, not by an
agency, and the last row's settings were chosen on these same questions, so expect less on new ones.

## The conflict, stated

- `CLAUDE.md` invariant 2: unknown is never all jurisdictions; it stores an empty array and yields a gap.
- ADR 0033 decision 6 reads that as "no chunk is returned for an unknown scope".
- ADR 0033 decision 1 already returns the *verdict* from the same guide, marked `not_established`.

So today a caller may hear "CNA: dental offices, target, state not established" but may not read the
condition printed beside it. Invariant 2 forbids treating unknown as a match. It does not say the text
must be hidden, but decision 6 does, so this needs the owner's ruling and not a code change.

## Proposal

1. `chunks` does not change: only state-confirmed text, same filter.
2. A new, separate list, `unconfirmed_chunks`, holds text of mode `unknown` or `varies_unspecified`. Each item
   carries `jurisdiction_status: not_established` and the existing reason `guide_names_no_states`.
3. It is filled only where ADR 0033's reach rule allows (`kind IN ('state','district')`). Never for a
   territory. Never for a Canadian province from a US guide.
4. The stored array stays empty and the coverage gap stays. Such text never confirms a state, never
   enters `writes_in`, and never changes a verdict.
5. A chunk that names other states only is still never returned.
6. The list is off unless the caller asks for it, so no present caller changes.
7. The cache key includes the new flag (invariant 14).

A separate list, not a mark on each chunk: a caller that ignores a mark would quote the text as
confirmed. A caller that ignores a list loses nothing.

## Risk

A producer may read a rule that does not hold in their state. Today they read nothing and are told there is
a gap. The label only helps if FBSPL AI shows it, so that must be agreed before the switch is used.

## Built

- Request flag `include_unconfirmed` (default false); response list `unconfirmed_chunks` (docs/03).
- The second search runs beside the first on one embedding, with its own filter
  (`Filters.blind_countries`) and its own `k`, so it takes no slot from confirmed text.
- The carrier's country decides where a guide may be shown. Text with no carrier has no country and stays
  out. Each item names the asked states it is not confirmed for (`not_established_for`), because a question
  may name Texas and Guam together.
- Agency private text of unknown state is not included, as recommended: the search is GLOBAL only.

- **An unknown state is not the same as "names no state".** Enrichment also stores as unknown a chunk that
  names states only to refuse them ("not available in: CA, TX"), only in a note, or with no clear
  statement. An audit on 2026-12-17 found the first build labelled those `guide_names_no_states`, which was
  false. `core/retrieval/unconfirmed.py` now reads the text again with the ingest reader (`find_hits`) and
  leaves out any that names a state (a lone code after a colon too: "not eligible: MI"), and any guide whose title names its states. On the dev corpus that is
  435 and 21 of 3,744 chunks. It is done after the search, over every candidate, then cut to `k`.

Measured on the live path with the dev corpus, same 15 questions: 3 of 31 facts without the flag; with it,
19 at k=8, 22 at k=20 and 26 at k=40. Median time is about 190 ms without the flag and 200 ms with it.
The questions are Claude's, not an agency's.

## Open

1. Who at FBSPL AI confirms that the label is shown with the text. **Until then no caller should send the flag.**
2. Text that names states but whose scope could not be read is in neither list. Some of it is what a
   producer needs most ("not available in TX"). Showing it needs its own true reason, so it is a new ruling.
3. The verdict side is looser than this list: `within_reach` takes one set of US states and Canadian
   provinces, so a US guide naming no state can still give `*_unconfirmed` for a province. Not changed here.
