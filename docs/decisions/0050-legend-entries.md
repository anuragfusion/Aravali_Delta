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
- A superseded document gets a new `document_id`, so a human must re-confirm after a reissue (see the carry-forward addendum below).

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

## Addendum: kind `lob` and a separate `code` (migration 0041)

A third kind of entry, `lob`, holds the line of business a section PRINTS: text copied from the page by
the reader and verified in code, like a legend or heading. It is data, not a decision.

- One table, three kinds. `level` stays for levels; the confirmed line of business goes in a SEPARATE
  column `code`, never in `level`. A `lob` never has a level or a mark; a legend or heading never has a
  code; `level` and `code` are never both set. CHECKs enforce all of it whatever the grants say.
- `code` is a foreign key to `lines_of_business (lob_code)`. That table is the only list of codes: there
  is no list in Python or in a CHECK. An unknown code is refused by the database; the owner adds the
  line to the reference data first.
- Confirmed once by a named human through `confirm_lob_entry(entry_id, code, reviewer)` (SECURITY
  DEFINER, service role, allowlist `legend_confirmers` checked in Python first), like a level. Never by
  a model, never by code. No pre-fill: an unconfirmed `lob` has `code` NULL, which is unknown.
- `confirm_legend_entry` returns `wrong_kind` for a lob, and `confirm_lob_entry` for a legend or heading.
- The ingest roles still insert the non-level columns only; `code` is not in their column grant.
- Downgrade refuses while any `lob` row exists; it does not delete evidence.
- Accepted exception: `aravali_owner` is the table owner (the migration role, not a runtime
  credential). It can UPDATE `code`/`level`/`confirmed_*` of an UNCONFIRMED row directly, without the
  function or the allowlist; its UPDATE policy only blocks edits of CONFIRMED rows. The invariant "no
  runtime role writes `code` or `level` except through the definer functions" is about runtime roles.
  `test_the_owner_role_can_still_edit_an_unconfirmed_row_but_never_a_confirmed_one` documents this.
- A confirmed lob pins its `lines_of_business` row through the FK, so retiring or renaming a
  `lob_code` needs a new code plus a supersede.
- `document_legend_entries_level_or_code` is implied by `code_only_on_lob` + `lob_has_no_level` and is kept as
  belt-and-braces; it cannot fire alone, so it has no test of its own.
- Both definer functions set `search_path = pg_catalog, public, pg_temp` (0040 used
  `public, pg_temp`; 0041 puts pg_catalog first so nothing in `public` can shadow a built-in).

## Addendum 2026-12-12 (owner plan W1: "meaning becomes data"): ingest writes the entries, level NULL

Nothing wrote `document_legend_entries` until now. Ingest does, so a named human can confirm levels before
the reading is switched to them (W3). It changes no chunk, row, hash or version.

- **What is collected** (`core/enrichment/legend_collect.py`, pure): kind `legend`, one entry per distinct
  printed wording `level_for` would look up. (1) Every matrix legend label (`Legend.entries[].label`): mark
  is the entry's symbol, `None` for a colour swatch; page is the legend's page; one per (page, mark,
  wording). (2) Every `table_row` `Cell.meaning` whose wording no legend entry already prints: once, on the
  first page seen, mark `None` (a cell carries no mark of its own). `mark_is_hint` is False and the
  evidence is the wording itself.
- **What is excluded:** a meaning the code composes and the page does not print: the double-mark text
  `Both marks are shown: ...` (`wording.BOTH_MARKS`, the same test `level_for` uses). Glyph modifiers
  (`Legend.glyphs`: `+`, `*`) modify and rate nothing, so they are not level entries.
- **Where it is written:** inside the run's own transaction, only on a path that writes the document: a
  changed crawl or upload (new `document_id`), a re-baseline and a re-enrich (the latest document).
  A noop, a halt and an enrich-retry write none. GLOBAL only: a tenant document writes nothing. A repeat is
  a no-op through the table's `UNIQUE NULLS NOT DISTINCT (document_id, page, kind, mark, wording)`, so a
  re-run on the same bytes (same `document_id`) never doubles.
- **Backfill:** `python -m ops.backfill_legend_entries SOURCE_ID ... | --all` re-derives the chunks of a
  source's latest document from its stored bytes (no model call), inserts the entries in one transaction
  and prints inserted / already present per source. It touches no chunk, row or run.
- **Not done:** `lob` and `heading` entries from the page reader are unchanged (still not wired). A
  glyph modifier may deserve its own kind later; none is added here.

## Addendum 2026-12-15: carry-forward is a proposal a named human applies (owner)

A reissued guide still starts with NO confirmation. `python -m ops.carry_forward list DOCUMENT_ID` shows
each unconfirmed `legend` or `lob` entry whose (kind, mark, wording after `norm`) a person confirmed on an
OLDER revision of the SAME GLOBAL source, with the old value, who and when; `apply DOCUMENT_ID --reviewer
NAME` confirms exactly those through the same definer functions, so the allowlist and confirm-once hold.

- Ingest never calls it (`test_ingest_never_confirms_a_carried_entry`). The model never sets a level.
- No proposal when the wording changed in any way, when the old confirmations for the key disagree, for
  another source, for a tenant document, or for a `heading` (its level belongs to its own page).
- No new column: a carried confirmation reads like a direct one (owner choice B, default). A
  `carried_from` column is possible later.
- Pure matcher `core/enrichment/carry_forward.py`; SQL `core/db/repositories/carry_forward.py`.

## Addendum 2026-12-16: entries before the first read at the live version (`ops/backfill_reader_entries.py`)

- **The problem.** A confirmed entry reaches a row only when the document is read again, and a re-baseline
  of unchanged bytes under the same parser, normaliser and reader version is refused (invariant 3,
  `core/hashing/rebaseline.py`, `rebaseline_same_versions`). Confirming does not change a version. So a
  document already read at the live version cannot take a later confirmation; its rows keep level
  `unknown` (a gap, never a wrong answer). Seen on Philadelphia (17 rows, 4 headings confirmed after the
  first read, replay `refused: rebaseline_same_versions`).
- **The call (owner, 2026-12-16, option 1).** Entries are inserted BEFORE the first read at the live
  version, from the replies already stored, so a person confirms and ONE re-baseline writes codes and
  levels together. For a document that is not yet at the live version the re-baseline is allowed (the
  reader version changes).
- **What the script does.** `ops.backfill_reader_entries`: for each pending source (last ok run not at
  the live run version, a stored reply under the live replies version), it calls the production
  `llm_read_silent` with a model that refuses every call and takes the queue it returns (the legend
  reader's entries, verified section headings, and the grid-column lines). It inserts only the entries
  not already queued, level NULL, in one transaction. Dry run unless `--write`. It writes no chunk,
  row, run, stored reply or confirmation; a source with a missing half is skipped and its pages named.
- **Not decided here.** A document ALREADY at the live version still cannot take new confirmations.
  The owner deferred the options (a digest of the confirmed entries in the reader version, which would
  reword invariant 3; or a version bump with no logic change, which would misdescribe the code).
