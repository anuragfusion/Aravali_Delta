# 0012: Level-2 facts need a confirmed source chunk (invariant 19, option b)

Status: accepted. Resolves the open conflict between invariant 19 / ADR 0010 D2 and the fact
tables pinning `carrier_to_agency` to rank 50 with no confirmation state.

## Decision
- `chunk_ledger` gains `confirmed_by`, `confirmed_at` and a generated `is_confirmed`. A **live**
  level-2 chunk must be confirmed (CHECK).
- `carrier_jurisdiction_status` and `appetite_rows` gain `state` (`live` / `quarantined`, no
  default) and `source_confirmed` (no default).
- A composite foreign key makes the fact's `(authority_type, source_confirmed)` equal its source
  chunk's. With `CHECK (state <> 'live' OR authority_type = 'carrier_published' OR
  source_confirmed)`, a live level-2 fact cannot exist without a confirmed chunk, and a chunk
  cannot be un-confirmed while a fact relies on it.
- Ingest roles cannot insert or update the confirmation columns. Confirmation is a human act
  through a reviewer path that does not exist yet (service role only).
- Resolution reads `state = 'live'` facts only. A quarantined level-2 fact still stores rank 50
  (the existing CHECK is unchanged) but is invisible to it.

## Why a foreign key, not a trigger
A CHECK cannot read another table; a trigger can be disabled or forgotten on a new fact table.
A foreign key is declarative and the database refuses the violation on every path.

## Consequence
Level-2 content is inert until the reviewer path is built (Phase G or later). That is the
intended safe default. `docs/02-schema.md` has not been edited: it needs these columns added by
a human, because the spec is frozen.
