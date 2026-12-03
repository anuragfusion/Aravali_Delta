# 0020. Tier 3 classifier, and a retry path for chunks that failed to enrich (Phase D, step 2)

## Decision
`core/enrichment/tier3_classifier.py` tags chunks with `document_kind`, `polarity` and `conditional`,
20 chunks to a `classify` call. `core/enrichment/run.py` enriches only chunks the ledger does not
already hold, so the call count follows the edit: a 42-chunk document with one changed chunk makes one
call with one row, an unchanged document makes none.

- **No authority for the model.** The schema forbids extra keys and has no field for jurisdiction,
  authority, scope or tenant (invariant 12). Text is JSON-escaped so it cannot close the `<data>` block.
- **Evidence in code.** A tag counts only if the words the model copied are in that chunk. Otherwise it
  is dropped to `unspecified`, which is an answer, not a failure, and is never read as a value (17).
- **Failure.** A row the model did not answer, or answered twice, fails. An off-schema batch is retried
  once in halves and never coerced; a row that still fails is quarantined `enrichment_failed:
  classifier` (invariant 6). A gateway or network error is not caught: the job fails and retries and
  nothing is written, as when the embedding provider is down.
- **Polarity** has no column yet; it lives in `provenance` as `target | acceptable | restricted |
  declined | unspecified` until structured extraction (PLAN Phase D2) gives it one.
- **Tier 4 is not built.** After tiers 1 to 3 no field is left empty: `unknown` is a determined mode,
  and a model must not fill it. The `extract` call count is zero by construction.

## The retry path (changes the delta engine)
A chunk quarantined as `enrichment_failed` or `enrichment_missing` used to be skipped on every later
crawl, because its hash was already quarantined. Now `fetch_quarantined_hashes` leaves those out, so
the next crawl enriches the chunk again, and `touch_retire_failed_attempts` retires the earlier failed
rows (state `retired`, `superseded_by` the new one; nothing is deleted, and only rows that were never
live are touched). A chunk quarantined for any other reason (an unreadable table) is still skipped.

**Limit:** the retry happens only when the document's content changes. An unchanged document is a
no-op at Gate 2 and never reaches enrichment, so a chunk that failed stays failed until a metadata
re-enrichment run (step 3) or a new document revision.

## Race
Hashes are read before the transaction. If a live chunk disappears in between, it arrives unenriched
and is quarantined `enrichment_missing`, which the retry path picks up next time.
