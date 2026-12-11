# ADR 0040: the re-baseline mode

Status: **accepted by the owner, 2026-12-08.** Builds on docs/04 ("Re-baselining"), ADR 0006 and ADR 0037
(release mode). Amends invariant 3 in CLAUDE.md.

## Why now

A chunker change re-reads every document of a carrier differently. The 30% halt then fires on every
source, and approving each halt is queue clearing, not review: the reviewer already knows what changed,
because they made the change. Approving halts by habit is how a real parser regression later gets
approved too. It came up twice: Chubb's segment fix (594 statements' text) and the Hartford class lists
(page-2 prose becomes one row per class). Twice is the signal to build the mode, not wait for a third.

Keeping the old prose beside the new rows instead would retrieve the same text twice and work against
the agreeing-statements rule (ADR 0039).

## Invariant 3, as amended

> A run proposing to retire or replace more than 30% of a source halts and stores nothing. Two runs are
> exempt from the halt, and only these: an approved release of that same halt, and an explicit
> re-baseline of unchanged bytes under a new parser or normaliser version. Neither is exempt from any
> other rule in this invariant.

Release mode had been breaking the old text since ADR 0037; the invariant is true again.

## What a re-baseline is

The SAME bytes, already stored for the source, read under the versions deployed now. The carrier
changed nothing; we did. "Unchanged bytes" is the condition that makes skipping the halt safe.

| Step | Behaviour |
|---|---|
| Gates 0-2 | skipped: the same bytes would stop a normal run at Gate 1 before the new chunker runs |
| Document | the same row is kept (same bytes, same document; 0029 forbids a second live copy). Only `can_express_decline` is updated (migration 0030 grants that one column) |
| Same hash | kept as is: id, lineage and vector. `chunk_hash` has no version and no ordinal in it, so "carry the embeddings across" needs no code |
| Same slot, new text | superseded as in any run: lineage carried, `revision + 1`. A quarantined replacement never retires its predecessor |
| Absent | **not retired in this run.** The absence is recorded (count 1, under the new versions); a later normal crawl, spaced, under the same versions, retires it through the existing path |
| 30% halt | skipped |
| Vanish halt | kept: if no old chunk survives at all (none matched, none replaced), the new chunker makes something unrecognisable. That is a bug, and the guard costs nothing. A person may release it after looking (addendum 2026-12-11) |
| Source crawl state | untouched (etag, last changed): nothing was fetched |

**Why absent chunks wait.** A second crawl adds no evidence here: the same chunker on the same bytes
gives the same result, one observation counted twice. The reason is different: a new chunker is the
least trusted moment to drop content, since it is unverified, which is why the re-baseline runs at all.
For one crawl interval the old prose stays live beside the new rows. It holds no statement, so
resolution is unaffected; only retrieval briefly shows both. That is cheap.

## Refusals (recorded on the run, never retried)

| Code | When |
|---|---|
| `rebaseline_bytes_changed` | the bytes differ from the live document's: a content change must not slip past the halt |
| `rebaseline_same_versions` | parser and normaliser equal those of the last run that WROTE chunks (`outcome = 'ok'`; a `noop` after a deploy records the new version while writing nothing, so it does not count) |
| `rebaseline_source_halted` | the halt is reviewed first |
| `rebaseline_source_disabled` | a disabled source serves nothing; re-reading it would bring its chunks back live |
| `rebaseline_no_document` | nothing to re-read |

## Starting one

`core/ingest_trigger.py:start_rebaseline(engine, enqueue, source_id)` points the run at the stored bytes
(the last writing run's `source_object_key`), with `mode = 'rebaseline'`. The worker checks again. It is
an operator's explicit action, never the default, never run on deploy. No API route yet: add one when an
operator needs it without the CLI.

## Not decided here

- ~~A halted re-baseline (the vanish halt) is released like any halt. Releasing it re-derives as a
  normal run, which Gate 1 would stop on the same bytes. Not built: no re-baseline has halted yet.~~
  Decided in the addendum below (2026-12-11).
- Chubb's 594 statements migrate with this mode, as separate work.

## Addendum 2026-12-11: releasing a vanish-halted re-baseline (parser plan D10, option D)

Status: **accepted on branch `shubham`, 2026-12-11; final when merged to main.**

**Why now.** The first chunker change measured through the parser plan's tools (chunker c8, ADR 0050:
stacked heading lines join into one heading) renames the heading path of every chunk in nine small
sources: four QBE grids, two QBE "at a glance" sheets, a retail sheet, AmTrust's IPA guide and a
management-liability guide, each with one to five live chunks. No old chunk survives, so their
re-baseline vanish-halts, and a release re-derived as a normal run, which changes nothing on the same
bytes. They could never take the change.

**Why not exempt re-baselines from the vanish halt outright.** For a source under
`halt_min_live_chunks`, the vanish halt is its only automatic guard: neither 30% rule (the crawl's or the
confirming crawl's) applies below the floor. Exempted, a broken chunker's garbled reading of a small
flyer would go live, and two spaced confirming crawls would retire the old text with no person ever
looking.

**The rule.**

1. A re-baseline still vanish-halts, exactly as before. A crawl or an unreleased run is never let
   through.
2. A person reviews the halt (the parser plan's review pack shows the rendered page beside the old and
   new chunks) and approves it through the existing release (`core/release.py`, ADR 0034), which
   re-derives the diff and refuses on drift.
3. The release run takes the mode of the run it releases (`RunInput.effective_mode`), so it re-derives as
   a re-baseline, not a normal run.
4. That run alone sets `DeltaConfig.vanish_released`, which lifts the vanish check and nothing else. The
   drift check (`release_drift`: the counts and versions the reviewer saw), the rows guard and every
   refusal but `rebaseline_source_halted` still apply. Absences are only recorded, as in any
   re-baseline; retiring them still takes spaced confirming crawls under the 30% rule.
5. After a successful released re-baseline the source returns to `active`, as after any release.

**Guards.** `tests/unit/test_delta.py`: `test_a_released_rebaseline_lifts_the_vanish_halt`,
`test_the_vanish_release_lifts_nothing_else`. `tests/unit/test_rebaseline_refusal.py`.
`tests/integration/test_rebaseline.py`:
`test_a_vanish_halted_rebaseline_released_by_a_person_applies_as_a_rebaseline`,
`test_a_released_rebaseline_that_differs_from_what_was_reviewed_stores_nothing`; and, unchanged,
`test_a_rebaseline_that_recognises_no_old_chunk_still_halts` and
`test_a_rebaseline_of_a_halted_source_is_refused`.
