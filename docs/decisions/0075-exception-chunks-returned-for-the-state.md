# ADR 0075: every returned chunk says how it meets the asked states; one excepting a state comes back for it (2026-12-14)

> Merge note (2026-12-29): this record was ADR 0055 on the shubham line and is ADR 0075 on the merged line (docs/decisions/RENUMBERED.md).

> Not merged (2026-12-30): the search-time labels and their migration (`vector_store.jurisdiction_exclusions`,
> 0050 in the trial) are left out of the merged line, provisionally. They are a new search-side feature built
> on the enrichment territory rules, which the draft ADR 0059 amendment does not extend; the reader's
> `excluded` effect would cover this later. The code this record describes is on the shubham line only.

> Ruled (2026-12-31, Shubham as track B owner): stays out. A state a guide excludes comes from the reader's
> checked `excluded` effect once the reader is in core, not from search-time labels.


Status: **accepted by the owner on branch `shubham`, 2026-12-14** ("do it", on the plan built from the
owner's state rules of the same day). Proposed 2026-12-12 and parked until those rules existed. Amends
ADR 0072 decision 1 (what `chunks` and `unstated_chunks` hold) and nothing else in it. Invariant 2 is
unchanged: no chunk gains an inclusion.

## The owner's rules (2026-12-14)

1. Only what the document states is known; nothing stated, nothing assumed.
2. A state outside an exclusion list is "not in the exclusion list", never included.
3. A licence is not appetite (ADR 0077).
4. No flattening and no inference between states: a California limit is never a Texas answer.

## Why

The tagger (`core/enrichment/jurisdictions.py`) records a state named in a negation or an exception as a
`jurisdiction_exclusion`; a line naming no state it includes stays `unknown` with an empty array
(invariant 2). On the dev database, 10 live chunks in 9 guides carry exclusions, all `unknown`, among them
Arch's "Environmental Consultants and Contractors (not available in NY)", QBE's "No Construction risks with
primary domicile in AK, AZ, CA, ...", and The Hartford's "Not currently available in Alaska, Indiana, New
York, Vermont and Washington". A New York request returned Arch's line only in `unstated_chunks`, the list
meaning "this guide states nothing about where it applies": untrue of a line that names New York.

## Decision

1. **Every returned chunk carries `jurisdiction_match`** (`core/retrieval/scope_label.py`, pure):
   - `stated`: its territory (its own, or its guide's) includes an asked state. In `chunks`.
   - `excluded`: its own text names an asked state as an exception. In `chunks` for that state, ranked by
     the same fusion as the matches. **It never means the chunk applies there**; the consumer must present
     it as the exception it is.
   - `not_in_exclusion_list`: its own text lists exclusions, none of them an asked state (rule 2). In
     `unstated_chunks`, never read as included.
   - `unstated`: it states nothing about states. In `unstated_chunks`.
   - `null`: no state was asked.
2. **A chunk excepting an asked state is not also in `unstated_chunks`.**
3. **Per chunk only.** An exclusion line is the chunk's own; it is not spread to the rest of its guide
   (rule 4). Whether a guide-level line ("Not currently available in ...") should label the guide's other
   chunks is open.
4. **`vector_store` gains `jurisdiction_exclusions`** (migration 0042), written from the ledger row by
   `write_chunk_vector` like every other filter column; existing rows backfilled. Resolution is unchanged:
   it reads `appetite_rows`, which carve exceptions out already (`core/retrieval/route.py`).

## Consequences

- `docs/03-api.md`'s chunk shape gains `jurisdiction_match`; it is additive.
- An exclusion tag that reaches too far now comes back as an exception for the state it names: Utica's
  "not available on Long Island in New York" is tagged as all of New York. That is the right place to show
  it (it is about New York), but the tag stays too broad (docs/verify.md).
- `core/retrieval/scope.py` now carries every field of the ledger row into a hit (it rebuilt hits field by
  field and silently dropped a new one).

## Rejected

- **A third list (`exception_chunks`).** Every consumer must adopt it before it helps, and it ranks a
  Texas restriction apart from the Texas answers.
- **Leave them in `unstated_chunks`.** That labels a line naming Texas as naming no state.
- **Tag the excluded states as inclusions.** That reads "no new residential in TX" as Texas appetite.
- **Spread a guide's exclusion line to its other chunks.** Inference (rule 4); open, not now.
