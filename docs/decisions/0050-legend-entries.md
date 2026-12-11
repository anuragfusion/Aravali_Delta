# ADR 0050: legend entries are per-document data; a level needs a named human, once (owner)

Status: **accepted by the owner.** Follows ADR 0038 (legend candidates carry no level).

## The rule

A legend or heading entry read from a page is stored in `document_legend_entries` with `level NULL`,
which means unknown. A level is set only when a named human confirms it, and only once.

- **Per-document data, not a CSV or a static per-carrier table.** What `*` means is a statement made
  by one document, on one page, in that document's words. A hand-kept table keyed on carrier would go
  stale silently when the guide is reissued, and would be a carrier branch in disguise. The row is
  tied to `documents` and is superseded with it.
- **C3: the model never sets a level.** The candidate has no level field (ADR 0038 addendum f); the
  table has no way to receive one from ingest. The ingest roles get INSERT on the non-level columns
  only, and no role has UPDATE or DELETE.
- **Confirm once.** `confirm_legend_entry(entry, level, reviewer)` is a SECURITY DEFINER function
  (fixed `search_path`, EXECUTE for the service role only). One UPDATE `WHERE level IS NULL`; it
  returns `confirmed`, `already_confirmed` or `unknown_entry`. A wrong confirmation is not edited: it
  is a new document revision. (`app_tenant()` is not used: it raises for GLOBAL by design.)
- **A named reviewer.** The repository refuses (`not_allowed`) a blank reviewer or one outside
  `Settings.legend_confirmers` (default `("anurag",)`) before touching the database; it is a person,
  never a model. The database backs it up: CHECKs make `level`, `confirmed_by` and `confirmed_at`
  null together or set together and forbid a blank `confirmed_by`. Invalid states are blocked by
  CHECK, not by grants alone.
- **Agencies read GLOBAL entries, never write them** (like `chunk_ledger`; invariant 1). RLS gives the
  agency roles SELECT on `tenant_id = 'GLOBAL'` and no write policy.
- **Duplicates.** `UNIQUE NULLS NOT DISTINCT (document_id, page, kind, mark, wording)`, so a heading
  (NULL mark) cannot be stored twice; the repository inserts with `ON CONFLICT DO NOTHING`.
- The allowlist (`Settings.legend_confirmers`) is application-side. The function refuses only a NULL, empty or
  padded reviewer (`no_reviewer`, mapped to `not_allowed`) and otherwise trusts the service role; a denylist of
  model names in SQL is not possible.
- Lengths are bounded by CHECK (wording 1000, mark 200) so a long text cannot overflow the btree row limit of
  the unique key and abort an ingest transaction. A candidate over the limit raises; it is never truncated.
- `aravali_owner` has policies on the table only so the definer function can run under FORCE RLS
  (the precedent is migration 0019); the owner is used for migrations, never at runtime. Its UPDATE policy is
  `USING (level IS NULL)`, so confirm-once holds even for the owner. Its INSERT policy stays (GLOBAL only):
  it is the migration role, the tests reach the CHECKs through it, and 0019 does the same.

## How a human confirms

`python -m ops.confirm_legend list <document_id>` prints each entry with its level or `unconfirmed`.
`python -m ops.confirm_legend confirm <entry_id> <level> --reviewer NAME` confirms one, once; NAME is typed
by the person (no default) and must be in `legend_confirmers`, else nothing is written and the exit is 1.
It runs as the service role, the only one that may execute `confirm_legend_entry`.

## Follow-ups, not now

- No `chunk_id` or `reader_version` evidence column: evidence is a page quote. Decide later.
- No `audit_log` row on confirm.
- A superseded document gets a new `document_id`, so a human must re-confirm after a reissue.

## Import boundary

`core.db` already imports `core.enrichment` (`repositories/appetite.py`) and no import-linter contract
forbids it, so the repository takes `LegendCandidate` directly.

## Document scope

A legend printed on one page applies to every page of the document (rule C,
`core/enrichment/legend_scope.py`, pure). Only `kind = 'legend'` entries are document-wide; a heading's
level belongs to its own page or section. An entry with no mark, or a hint mark, is never matched to a
cell and is kept for the reviewer. One distinct wording for a mark resolves it document-wide (level is the
confirmed level, else unknown). Different wordings for one mark are a `legend_conflict`, and two different
confirmed levels for one wording a `level_conflict`: the level is unknown and every wording is kept with
its page; none is picked. A mark in no entry is absent, and the consumer reads that as unknown with reason
`no_legend`. Unknown is never false.
