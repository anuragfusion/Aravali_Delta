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
