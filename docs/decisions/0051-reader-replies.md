# ADR 0051: a page reader's reply is an artifact, stored once, keyed by the bytes (owner)

Status: **accepted by the owner** (plan 2026-12-12, P1; decisions 2026-12-13). Follows ADR 0050.

## The rule

The model's reply for a page (`sections` and `legend`, each a "half") is stored once in
`reader_replies` (migration 0042) and reused instead of calling the model again. Reading the same
bytes under the same reader gives the same rows on every crawl, because it is the same reply.

- **The reply is an artifact like the PDF bytes.** Key: `(raw_hash, page, reader, reader_version)`.
  `raw_hash` is the SHA-256 of the document bytes (`core.hashing.hashes.raw_hash`), not a
  `document_id`: identical bytes fetched again, or under a new document revision, reuse the reply.
  `reader_version` (`core.enrichment.read_document.version_for`) hashes both prompts and the model
  alias, so a different reader never reuses another reader's reply.
- **Stored even when the run later halts** (owner decision 2026-12-13). Otherwise the release
  recompute of a halted run calls the model again, gets a different reply, and fails its own drift
  check. The reply records what the model said about bytes; it is not a chunk and changes no state,
  so storing it outside the run's outcome breaks nothing in invariant 3.
- **A failed read is never stored** (owner decision). A half with `reading` None or `failure` set is
  returned for this run (the page is counted unread) and read again on the next crawl.
- **Never overwritten.** Inserts are `ON CONFLICT DO NOTHING`; no role has UPDATE or DELETE. A second
  reply for a stored key is dropped and the first stands.
- **A `reader_version` change re-reads.** Nothing under the old version is reused or deleted. Under
  invariant 3 such a run is a re-baseline: CLAUDE.md now reads "unchanged bytes under a new parser,
  normaliser or reader version".
- **GLOBAL only, so no tenant column.** Only GLOBAL carrier documents are read by the page reader. The
  agency roles (`aravali_api`, `aravali_tenant`) have no grant; `aravali_global` and
  `aravali_service` have SELECT and INSERT. RLS is enabled and forced as a second wall, with policies
  for those two roles only. If a tenant document is ever read, this table needs a `tenant_id` and its
  RLS first: a tenant's page text in a reply is tenant data.

## Code

`read_missing(gateway, doc, pngs, cfg, stored)` loads each stored half (no model call), reads only the
missing halves (same semaphore as `read_pages`, which is now `read_missing` with nothing stored) and
returns the pairs and the new, successful halves to store. `core/db/repositories/reader_replies.py`
has `fetch_reader_replies` and `insert_reader_replies`. Wiring into ingest is the next phase.

## Not now

- No deletion of replies under a retired `reader_version` (they are small; decide when it matters).
- A stored reply that no longer validates against its schema raises loudly; it is never skipped.

## Addendum 2026-12-14: a logged discard (owner decision; migration 0045)

"Never overwritten, never deleted" made a wrong reply permanent. Measured on the dev corpus: 177 stored
`sections` replies are empty; 171 are covers and contact pages, but 6 pages in 5 documents carry live
pattern rows, so the reader most likely missed them. With no way out, every later crawl reuses the miss
for free, and nobody sees it.

The owner chose a signal and a person, not an automatic retry:

- **Signal.** `reader_empty_with_pattern_rows` (printed after every batch, `ops.batch_signals`) counts
  pages of current GLOBAL documents whose stored `sections` reply, under the newest reader version
  stored for those bytes, is empty while live non-reader appetite rows sit on that page.
  `--list-empty` lists them (source, page, rows). It is for a person to review; the reader never
  reads it.
- **A logged removal only.** The one way out of the cache is the SECURITY DEFINER
  `discard_reader_reply(raw_hash, page, reader, reader_version, by, reason)`, EXECUTE for the service
  role only. In one statement it moves the row into `reader_reply_discards` with the reply whole, who
  and why (CHECKs: neither blank), and returns whether a row moved. No role has DELETE on
  `reader_replies`; nobody may change or delete a discard record. The old reply is kept because it is
  evidence: what the model once said about these bytes, and the baseline the re-read is compared to.
- **Re-read by hand.** `ops.reread_pages --source S --page N --by NAME --reason TEXT [--dry-run]`
  reads both halves of the named pages of the source's current document with the live `extract`
  alias (`read_missing`, nothing stored given). Then, in one transaction, each half read successfully
  replaces its stored reply through the function. A half whose new read failed keeps its old reply,
  so a failed re-read never leaves a page worse off than before. Old and new counts (sections,
  classes, legend entries) are printed side by side.

Nothing re-ingests: the next crawl or re-enrich of the source uses the new reply like any stored one.
A new reply on unchanged bytes can change rows. That is a re-enrich of the same bytes under the same
reader version, and invariant 3's rules for such a run apply unchanged.

## Addendum 2026-12-14: the model is part of the reader version

`version_for` hashed both prompts and the alias `extract`, so changing the model behind that alias left
`reader_version` unchanged and would have put two models' rows under one version. The alias stays (tenant
keys and the BYO catalog hang on its name). Instead `ReadConfig.model_tag`, set from
`Settings.reader_model_tag`, is hashed with it (`alias|tag`); an empty tag hashes the alias alone, so
replies stored before the tag keep their key. Three tests hold the line
(`tests/unit/test_reader_model_tag.py`): the version changes with the tag; `ops/litellm/config.yaml`'s
`extract` model must contain the tag; every `ReadConfig(` call in `core/` and `ops/` names `model_tag`
(the `--alias` overrides of the two CLIs use the alias name as the tag).

The live tag is `haiku-5-5` (owner 2026-12-14, after the 7-model regression on the 12 labelled pages).
Every reply stored under `haiku-4-5` is therefore under another version: nothing is deleted, and a read
under the new tag stores a new reply beside it. Nothing re-reads on its own; the dev re-baseline is a
separate, predicted and approved step. Page reads never use `extract-fallback` (fallbacks are disabled
for them), so it stays Haiku 4.5 for any other `extract` caller. Not done: reading the served model id
back from the gateway response; the tag is kept in step with the config by the test, not proven by the
proxy.

## Addendum 2026-12-15: a failed read is asked again, only when it may work next time (owner)

Evidence: on one 80-page guide all 17 failed reads were sections reads that came back off-schema; their pages
were no longer than the pages that read fine (1,009-1,636 characters against a median of 1,392 for the good
non-empty ones), so size is not the cause and no page split is built (ADR 0055).

- `Settings.reader_read_attempts` (default 2, 1-3) is passed by the ingest run as `ReadConfig.attempts`
  (default 1: every ops script keeps one call). A half that failed `off_schema` or `gateway` is asked again
  with the SAME prompt and image, up to `attempts` calls; `truncated` and `rejected` are never asked again.
- No new prompt and no model change, so `reader_version` is unchanged and stored replies stay valid. A
  recovered read is stored like any other; a half that still fails is not stored (as before).
- `PageRead.attempts` and the page count `reads_retried` say how often it was needed.
- Cost: one extra call per failed half (about $0.01 each).
