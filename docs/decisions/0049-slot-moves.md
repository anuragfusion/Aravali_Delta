# ADR 0049: a hash match whose slot moved is moved, not superseded (owner, 2026-12-10)

Status: **accepted by the owner, 2026-12-10** (option a). Extends ADR 0006 (the three-way diff) and
the in-place fence of ADR 0044, which asks a new in-place column for its own ADR: this is it.

## The failure

Dev, 2026-12-10: the c7 re-baseline of a Penn National PDF rolled back with `UniqueViolationError`
on `chunk_ledger_live_slot`. A prose `slot_key` is `{stable_path}|{n}`, `n` counting occurrences
under the path (`core/chunking/chunk.py`). A new chunk now came first under `1-800-766-2245 > Text`,
so an unchanged chunk read at `|2`, not `|1`. `diff_chunks` matches by hash first, so the old row was
only touched and stayed live at `|1`; the new chunk was then inserted at `|1` on top of it. Any
reordering inside one heading does this, on a crawl or a re-baseline, and the whole run rolls back.

## The rule

A live chunk matched by hash that the reading puts at another slot takes that slot **in place**:
`slot_key` alone changes. Text, `chunk_hash`, `chunk_id`, `lineage_id`, `revision` and the vector
stay. It is not superseded: its text did not change, so invariant 5 is not engaged.

- `Delta.moved` is the part of `to_touch` whose slot differs. A move changes no answer, so it is in
  no count and never counts to the 30% halt.
- `ledger.touch_move_slots` moves in two steps so no slot ever holds two live rows (swaps, shifts):
  every mover, and any other live row still on a slot a mover goes to, first steps to a parked slot
  `{slot}#parked:{chunk_id}` that no reading makes; then the movers take their slots.
- The other live row on a target slot is a chunk this reading no longer makes. It is **parked, not
  retired**: still live, its absence recorded, retired only by spaced crawls (invariant 3). If its
  text comes back, the hash match moves it to whatever slot the reading gives it.
- `_write` order: seen, absences (a retirement frees its slot first), moves, new chunks,
  replacements.
- Migration 0038 grants UPDATE (`slot_key`) on `chunk_ledger` to the ingest roles. Nothing else:
  `text`, `chunk_hash`, `stable_path` stay ungranted (`test_ingest_roles_cannot_overwrite_a_chunk_in_place`).

## Guards

`tests/unit/test_delta.py`: `test_a_hash_match_at_a_different_slot_is_a_move_not_an_insert`,
`test_a_hash_match_at_the_same_slot_is_not_a_move`, `test_a_move_does_not_count_toward_the_halt`.
`tests/integration/test_slot_moves.py`:
`test_a_chunk_whose_slot_moved_keeps_its_id_and_moves_its_slot`,
`test_two_chunks_that_swap_slots_do_not_collide`,
`test_a_moved_chunk_is_not_superseded_and_keeps_its_vector`,
`test_an_unchanged_chunk_shifted_by_a_new_chunk_does_not_collide` (the Penn National shape),
`test_a_rebaseline_that_shifts_an_unchanged_chunk_does_not_collide`,
`test_a_move_onto_an_absent_chunks_slot_parks_it_live_and_recorded`.

## Not covered

Re-enrich (`core/hashing/re_enrich.py`) proves the reading is the ledger's slot for slot before it
writes, so a moved slot stops it with `re_enrich_content_differs`; re-baseline first, as before.

## Addendum 2026-12-10: grant on retired rows, review by lineage, parked chunks

- **The 0038 grant is column-wide, so it also covers retired rows.** `UPDATE (slot_key)` is granted on
  `chunk_ledger` to `aravali_tenant` and `aravali_global`, with no row filter. A retired chunk's slot_key
  is never read to decide anything live, so this is harmless; recorded here so nobody has to rediscover it.
- **Review confirms by lineage, not by slot (migration 0039).** A slot is a position, a lineage is an
  identity. `confirm_chunk` retires the predecessor with `lineage_id = c.lineage_id AND state = 'live'`.
  If another lineage now holds the slot, it refuses with `slot_taken` (409). If a confirmed replacement
  (revision > 1) has no live predecessor, it retires nothing and writes a second audit row,
  `confirm_chunk_predecessor_missing`. Reject clears staleness by lineage.
- **The leftover sweep names a successor only of the same lineage**; otherwise `superseded_by` stays NULL.
- **Parked chunks drain.** A parked chunk (`slot_key LIKE '%#parked:%'`) returns to a slot on a later
  reading with the same chunk_id, lineage and vector (test:
  `test_a_parked_chunk_returns_to_a_slot_on_the_next_reading_with_the_same_id`). The ops signal
  `parked_chunks` counts them; one that does not drain is a leak.
- Not changed, noted: `touch_retire_failed_attempts` (slot + hash identity) can leave an old failed
  enrichment attempt quarantined after a slot move; `re_enrich`'s `displaced` is by slot and is guarded
  only by a refusal.
