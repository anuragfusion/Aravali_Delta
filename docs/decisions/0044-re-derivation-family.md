# ADR 0044: the re-derivation family: re-baseline, re-enrich, enrich-retry

Status: **accepted by the owner, 2026-12-08.** Extends ADR 0040 (re-baseline). Closes the dev check
ADR 0043 left open.

## The failure

Three symptoms, one cause. Nothing re-derived downstream data from content that had not changed:

1. A chunk quarantined because enrichment failed was never tried again unless the bytes changed (Gate 0
   noops; a re-baseline refuses the same versions). Bedrock dropping connections three times made
   permanent coverage holes.
2. The New York scope (ADR 0043) is enrichment, not chunk text: the hash did not move, so the 606 rows
   on dev stayed `unknown`.
3. Every future enrichment fix would reach new documents only, silently.

## The family

All three "re-derive downstream from unchanged upstream". Each runs from the bytes the source's last
write stored, never a fresh fetch, and shares one set of guards. A fourth variant goes here, not
beside it.

| | Re-baseline (ADR 0040) | Re-enrich | Enrich-retry |
|---|---|---|---|
| Parser | NEW version | SAME version | SAME version |
| Enrichment | kept for unchanged text | redone, deployed version | redone, failed chunks |
| Touches | live chunks | live chunks | quarantined chunks only |
| Proves first | bytes same, versions differ | the reading is the ledger's | the reading is the ledger's |
| 30% halt | exempt (invariant 3 names it) | **kept** | not applicable: retires nothing live |
| Started by | operator, named sources | operator, named sources | the schedule (GLOBAL worker) |
| Mode | `rebaseline` | `re_enrich` | `enrich_retry` |

Shared guards (`_operator_run`): named source, not halted, not disabled, a written document to re-read,
no other run open, never on deploy. Invariant 3's two-crawl rule does not apply to any of them: none
is a crawl, and none retires on absence.

## The decisions

1. **From the stored bytes, not the ledger text** (owner, correcting the first proposal). The ledger
   holds no table cells, and the document scope is found among all of a document's chunks. The bytes
   are re-parsed under the SAME parser and the reading is matched to the ledger, slot by slot and hash
   by hash, before any model is asked. A mismatch is `<mode>_content_differs`: re-baseline first. A
   live chunk already recorded absent under these versions is left alone (it waits for its confirming
   crawl).
2. **The hash stays the hash.** `enrichment_version` is not in it: the hash names the content. A
   changed chunk's next revision has the same hash and slot, so the old revision is retired FIRST, in
   the same transaction (`superseded_by`, `retired_at`): one live row per slot, invariant 5.
3. **The vector is carried, never re-embedded.** The text did not change. The stored numbers and the
   model that made them are copied onto the new revision; the vector's metadata is rebuilt from the
   new ledger row, so it carries the new enrichment. Without this every enrichment fix is a corpus
   re-embed, and some fix gets put off for it.
4. **Only a real change supersedes.** What enrichment wrote (ledger fields and appetite rows), read
   back, is compared with what it would write now. The same: the chunk is only marked current. So the
   halt counts real changes, and a version bump that changes nothing supersedes nothing.
5. **A failed re-enrichment leaves the chunk as it was.** Not quarantined beside it, not nulls
   (invariants 3 and 6). Its version stays old, so the next re-enrich takes it up.
6. **Re-enrich keeps the 30% halt** (owner). A re-baseline's output is structurally the same, and its
   guard proves it; a re-enrich's output is meant to differ, and the guard proves only that the chunks
   are the same, not that the new enrichment is right. A bad enrichment change can turn thousands of
   answers. CLAUDE.md is not changed: a released halt is already exempt.
7. **A release checks the enrichment version** (owner). Approve cannot re-derive a hash diff (there is
   none); it checks that the enrichment the reviewer saw is the one deployed. The release run re-checks
   counts, parser, normaliser and enrichment version before writing. Otherwise "approve X, apply Y"
   returns.
8. **Retry is scheduled; re-enrich is not** (owner). Retry touches only chunks already failed: the
   worst it can do is fail again. Re-enrich touches live chunks, where an operator's control matters.
   Retry backs off (base, 2x, 4x ...) and after `enrich_retry_max_attempts` sets `enrich_given_up_at`:
   the ops view shows `health = review`. Caps: `enrich_retry_max_chunks` per run,
   `enrich_retry_max_sources` per tick. A retry that succeeds where its crawl had left a stale
   predecessor makes the replacement that crawl meant to make.
9. **Level-2 chunks are not re-enriched.** A new revision of carrier-to-agency content would need a
   person's confirmation again (invariant 19); it is left as it was.

## The fence: what may be updated in place on a chunk

Invariant 5: a chunk is superseded, never overwritten. Migration 0031 grants UPDATE on four more
`chunk_ledger` columns. **These four are the only in-place updates this ADR allows on a chunk:**

| Column | Written when | Why it is not an overwrite |
|---|---|---|
| `enrich_attempts`, `next_enrich_at`, `enrich_given_up_at` | a retry of a QUARANTINED chunk fails again | retry bookkeeping; no content, never on a live chunk's answer |
| `enrichment_version` | a re-enrich re-derives EXACTLY what the chunk already holds (ledger fields and appetite rows compare equal) | it records "checked under version X, same result"; nothing the chunk says changes |

Anything else a re-enrich changes is a new revision. The guard on the fourth is
`test_a_version_bump_that_changes_nothing_supersedes_nothing` with
`test_re_enrich_supersedes_in_one_transaction_one_live_per_slot`: an enrichment that differs in any
written field supersedes, one that does not only marks. A future change that wants a fifth in-place
column needs its own ADR, not a grant.

### Compared as read (owner, 2026-12-08)

"Identical" means identical as the reader reads it, not as raw JSON spells it: the same principle as
`chunk_hash`, which hashes normalised text so a meaningless difference of representation is not a
change. This is a fix to the comparison, not an exception to the fence: raw JSON was comparing the
wrong thing.

Found on dev: the first re-enrich of Hartford CA halted 96 of 102. Every one differed only in
`appetite_rows.provenance`: rows a re-baseline kept from before c3 have no `conditions` key, and the
re-enrichment writes `conditions: []`. Both mean "no conditions" and give the same answers. Approving
would have been ~2,700 revisions and ~21 reviews that change no answer: a drill, not a review, and the
reviewer who learns to approve those approves the real parser regression the same way.

- **One entry today: an absent `conditions` key is `[]`** (`row_form`). It is for absent-vs-empty of
  that one collection key and nothing else. Every new entry needs its own reason written here; "the key
  was missing" is not one. The place this comparison normalises must not become a list of "if X is
  missing assume Y", because that is where a real change would hide.
  `test_no_key_but_conditions_is_read_absent_as_empty` is the tripwire.
- **One reader.** `stored_conditions` (core/db/repositories/appetite.py) is the contract for
  `provenance.conditions`, used by resolution and by this comparison. `prov["conditions"]` raises
  on the rows written before c3. `test_provenance_conditions_has_one_reader` fails on a second read.
- **No backfill.** Writing the key into the old rows would update live provenance in place, which the
  fence above forbids. The old rows keep no key and are marked with the version that checked them.

### Re-enrich re-derives the deterministic tiers only (owner, 2026-12-08)

> Re-enrich re-derives only the **deterministic** tiers. What a model produced is carried, never asked
> for again. Running the model again is its own explicit decision.

Tier 3 is a model call, and a model's output is not deterministic. With the classifier on, every
re-enrich would come out slightly different and supersede everything; `classify_enabled` being off
today (ADR 0035) was only the first way it showed. The rule does not rest on that setting: it stays
right the day the classifier is turned back on.

- A re-enrich calls no model (`enrich_all(..., classify=False)`) and carries every provenance entry
  whose method is in `CARRIED` (`classifier`, `llm`, `human`: everything code did not produce), with the
  `document_kind` and `conditionality` columns, from the live revision (`carry_model_output`). Guards:
  `test_re_enrich_never_erases_classifier_output_it_did_not_rerun` (classifier off and on: nothing
  superseded, the model never called) and `test_only_deterministic_and_pattern_output_is_rederived`.
- An enrich-retry still runs tier 3: the failed model call is what it retries.
- Found on dev: CNA `#kimi20` halted 67 of 78 (rejected by anurag); Chubb `#retry1`, run
  `01a255b5-fc0e-70eb-a0d0-3dafd60f1316`, was under 30% and **superseded 6 chunks** (5 prose, 1
  table_block) that now have no classifier output, unlike the rest of their source. Nothing reads those
  fields (grep of core/retrieval, core/resolution, api, 2026-12-08); the tags survive on the retired
  revisions. Left as they are: restoring them is 6 more revisions changing no answer.
- **The batch runner stops at the first change**, in code: by default `ops/rebaseline.py` takes one
  source at a time and stops at the first run that is not `ok` or that inserted or retired anything
  (`fetch_run_changes`), before the next source. `--allow-changes` lifts it; an enrich-retry is exempt,
  since changes are its job. The 6 above were applied because the check ran after the batch.

### A quarantined leftover is superseded by its slot's live chunk (owner, 2026-12-08)

A quarantined row whose text no reading makes any more, at a slot whose live chunk this reading does
make, is superseded by that live chunk in the same write (`touch_retire_quarantined_leftovers`, in
`_write`: crawls, uploads, releases and re-baselines alike): retired, `superseded_by` naming the live
chunk, never deleted (invariant 5). No retry can take such a row up, and left alone every parser change
adds a layer to the ops view's `quarantined_chunks` until a number that is never zero stops being read,
and the day a real quarantine comes nobody sees it (as 26 pending runs sat three days unseen). A
quarantined row the reading still makes (a replacement waiting for its retry) is never touched. Such a
retirement is not a change to the batch runner, but it is on the run's record (`leftovers_superseded`, below). Guards:
`test_a_quarantined_leftover_is_superseded_by_the_live_chunk_of_its_slot`,
`test_a_quarantined_chunk_this_reading_still_makes_is_never_superseded`.

### A run records what it did (owner, 2026-12-08; migration 0032)

`ingestion_runs.chunks_inserted`, `chunks_retired` (rows that were live) and `leftovers_superseded`,
written by every run that finishes, all three or none. The runner's guard reads `chunks_inserted` and
`chunks_retired` from the record; it first inferred them from ledger timestamps inside the run's
window, a guess about our own writes that broke in a test whose clock was not the database's. The
guard's count and the run's record are two things: a leftover is not a change to any answer, so the
guard leaves it out, but the record keeps it, or "retired 0" would read six months later as nothing
happened. A noop or halted run records 0; NULL is a run from before 0032 or one that ended in error,
and the runner reads it as unknown, never 0 (it stops). Guards:
`test_a_run_records_what_it_inserted_and_retired`, `test_run_counts_are_recorded_together`.

The INSERT grant on `enrichment_version` is needed, not redundant: since migration 0015 the ingest
roles hold INSERT on a column list (42 of 45 columns on 2026-12-08), not on the table, so a new
column is not insertable until granted.

## Watch, not built

Twenty-one sources halting on one enrichment change means twenty-one approvals of the same
transformation. The first review is real; if the rest become routine, people approve without looking
and the halt stops being a review. A release preview that says "this is the same transformation as
run X" would keep the later approvals informed. Not built: watch for it.

Tenant sources: the tenant worker's role sees one tenant at a time, so nothing ticks over them; their
failed chunks are retried by an operator (`--mode enrich_retry`).

## Consequences

Migration 0031: `chunk_ledger.enrichment_version`, `enrich_attempts`, `next_enrich_at`,
`enrich_given_up_at`; `ingestion_runs.enrichment_version`; modes `re_enrich`, `enrich_retry`.
`ENRICHMENT_VERSION` (core/enrichment/version.py) must be bumped whenever enrichment output changes.
Rows written before 0031 have a NULL version, never read as current: the first re-enrich of a source
compares and marks them, superseding only what differs.

### Addendum: a quarantined orphan is retired with no successor (owner, 2026-12-10)

The successor rule above needs a live chunk at the same slot. When a reading stops making a slot at
all, a quarantined row there has none, and it is not in the diff either (absence is recorded for live
chunks only), so nothing ever reached it. Seen on dev: the c5 chunker read nine one-colour flyer dot
motifs as decoration rather than as unreadable matrices, the re-baseline of the 8 documents recorded
their pages as `none`, and the 9 `unreadable_table` blocks stayed quarantined for good, holding the ops
view's quarantined count at 28.

Rule: a quarantined row whose text AND slot this reading does not make is retired in the same write,
with `superseded_by` NULL (`touch_retire_quarantined_orphans`, in `_write`, all modes like the
successor rule). Retired, never deleted (invariants 4 and 5). Invariant 3 is not engaged: it protects
content that was served, and a quarantined row was never live and never indexed. A live chunk missing
from one reading still only has its absence recorded. A reading with no chunks at all retires nothing:
a parse that failed is no evidence that a slot is gone. Both kinds are counted in the run's
`leftovers_superseded` (an orphan is superseded by nothing; the column name predates it).

Guards: `test_a_quarantined_row_whose_slot_no_reading_makes_is_retired_without_a_successor`,
`test_a_quarantined_row_this_reading_still_makes_is_never_retired_as_an_orphan`,
`test_a_live_chunk_whose_slot_vanished_is_only_recorded_absent_never_retired`,
`test_an_empty_reading_retires_no_quarantined_row` (tests/integration/test_quarantine_orphans.py).

Applying it to the 8 documents takes a re-baseline, which a same-version run refuses: CHUNKER_VERSION
c6 is bumped with no change to chunk output, as c4 was, so that the re-baseline can run.

### Addendum: a hash match whose slot moved is moved, not superseded (owner, 2026-12-10)

A fifth in-place column under the fence above, with its own ADR as the fence asks: `slot_key`, for a
live chunk matched by hash that the reading puts at another slot (migration 0038). Text, hash, id,
lineage and vector stay. See ADR 0049 for the rule and its guards
(`test_an_unchanged_chunk_shifted_by_a_new_chunk_does_not_collide` and the rest of
tests/integration/test_slot_moves.py).

## Addendum 2026-12-10: the 30% rule on a confirming crawl of unchanged bytes

The unchanged path (a 304 or the same hash) confirmed pending absences with no 30% check, so a
re-baseline, which is exempt from the halt, could be followed by a confirming crawl that retired
more than 30% unchecked. `check_absence_halt` (core/hashing/delta.py) now asks first: the number of
absences this crawl would confirm, over the live chunks, same floor (`halt_min_live_chunks`), same
release exemption, "more than" the fraction. A halted confirming crawl stores nothing and needs its
own approved release. Tests: `test_a_confirming_crawl_of_unchanged_bytes_cannot_retire_over_the_fraction`,
`test_a_confirming_crawl_within_the_fraction_still_retires`, and the two unit tests of the boundary.
Two old tests that encoded the unguarded behaviour were changed (rebaseline: 9 of 30 absent, not 10;
release: the second crawl of 17 of 44 now halts).
