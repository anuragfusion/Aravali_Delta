# Ingestion

## The gates, in order

**Gate 0 — conditional request.** Send `If-None-Match` / `If-Modified-Since`
from `sources_registry`. A 304 ends the *fetch* for that source.

It does **not** end the run. A successful 304 is positive evidence that the
document is unchanged, so it confirms the continued absence of every chunk
already pending retirement. Gates 1 and 2 behave the same way. See
"Retirement" below — short-circuiting these gates before the retirement
counter is advanced is a deadlock: a chunk pending retirement after one crawl
never sees a second evaluation and stays live for ever.

**Gate 1 — raw hash.** SHA-256 of the bytes. Unchanged → update
`last_crawled_at`, stop.

**Gate 2 — content hash.** Normalise first: strip boilerplate, collapse
whitespace, drop the "printed on" date, drop session ids from URLs. Hash the
result. Unchanged → stop. This gate catches the PDF that is regenerated
nightly with an identical body.

**Gate 3 — chunk diff.** Only now do we parse and chunk. Three-way set diff of
chunk hashes:
- `to_embed` — new hashes. Embed these.
- `to_touch` — hashes present in both. Update `last_seen_at` only.
- `to_retire` — hashes absent now. Candidates for retirement.

## Safety rails

- **30% rule.** If retirements **plus replacements** exceed 30% of the
  **source's** live chunks, halt the run, flag for review, change nothing.

  The denominator is the source, not the document — a source whose single
  document is replaced wholesale has no stable document to measure against.
  Replacements count toward the threshold because a parser regression that
  garbles text at unchanged paths produces replacements, not absences: it
  would otherwise slip past both the two-crawl rule and the halt, rewriting
  the corpus with garbage in one run. A parser regression and a
  genuine rewrite look identical at this layer; one of them is recoverable.
  The rule applies only above a minimum live-chunk count (a setting), so a
  ten-rule SOP is not halted by four edits.
- **Supersede, never overwrite.** New document revision, `superseded_by` on
  the old. Answers given last month must stay explainable.
- **One transaction.** Ledger insert, retire, vector upsert and
  `corpus_epoch` bump commit together or not at all. Parsing, enrichment and
  embedding happen **before** it opens — a transaction must never be held
  across a model call.

## Retirement

Two cases, and conflating them is what produces a corpus that contradicts
itself.

**Replaced at the same slot — supersedes immediately, if the replacement is
live.** A chunk whose `stable_path` now carries different text has been
positively replaced. The new text is evidence, not absence. Retire the old
chunk in the same transaction that inserts the new one. **If the replacement is
quarantined, the predecessor stays `live` and is marked `is_stale`**; a
quarantined replacement never retires anything (`02-schema.md`, invariants 3
and 6). The reverse holds once a later reading makes the slot's text live: a quarantined row that
reading no longer makes is superseded by the live chunk, never deleted (ADR 0044). This amends ADR 0006: a replacement can retire in one crawl; an absence
cannot. Waiting two crawls here means "roofing: declined"
and "roofing: target" are both live at the same path at the same authority
level for a full crawl cycle, and resolution has no basis to choose — it ties
on date, ties on confidence, and returns unresolved. The carrier appears to
contradict itself because of our retirement policy.

**Absent with no replacement — two crawls.** `stable_path` is gone entirely.
This is where a login wall, a CDN error page or a parser regression is
indistinguishable from a deletion, so it needs confirming.

`chunk_ledger.pending_retire_count` persists the count. It increments on a
successful crawl that confirms absence, **including a 304 and a Gate 1 or
Gate 2 "unchanged"**, and resets to zero the moment the chunk is seen again.
At 2 the chunk retires. The first absence records `first_absent_at`,
`absent_parser_version` and `absent_normaliser_version`; the second counts only
if it is at least one crawl interval later and under the same versions. A
different version **resets the count to 1 under the new version**.

**Uploaded sources are not crawled.** A tenant upload (SOP, carrier email) has
no second crawl. A new upload for the same source is an explicit revision:
chunks absent from the newer user-supplied version are a replacement set and
retire in that run (subject to the halt rule below), never left pending. A
removed prohibition must stop applying.

A confirming crawl must be independent of the first, or two crawls are one
crawl counted twice:

- **Minimum spacing.** At least one crawl interval apart. A stable login wall
  returns identical bytes every minute; confirming it ten times in an hour
  confirms nothing.
- **Same parser and normaliser version.** An absence observed under parser
  1.2 is not confirmed by an absence under 1.3; the second absence may be the
  new parser's bug. `parser_version` and `normaliser_version` are on the chunk
  for exactly this comparison.
- **One crawl per source at a time.** A per-source advisory lock. Two
  overlapping crawls would otherwise confirm each other within seconds.

**Re-baselining.** A parser or normaliser version bump changes every
`chunk_hash` in the corpus and would trip the 30% halt on every source. A
re-baseline run is an explicit mode: it recomputes hashes, maps old chunks to
new by `slot_key`, carries `lineage_id` and embeddings across where the
normalised text is unchanged, and does not retire or halt. It is never the
default and never runs implicitly on deploy.

**Re-enriching** (ADR 0044) is re-baselining's sibling: the same stored bytes, the SAME parser, the
enrichment deployed now. Every chunk records the `enrichment_version` that wrote it. The run first
proves the reading is the ledger's, slot for slot and hash for hash (else `re_enrich_content_differs`:
the parser moved, re-baseline first), before any model call. A chunk whose enrichment comes out the same
is only marked current; one that changed is superseded by its next revision (same hash, same slot, same
lineage), its vector carried, never re-embedded; one whose enrichment fails is left as it was. Unlike a
re-baseline it keeps the 30% halt: its output is meant to differ, and a bad enrichment change can turn
thousands of answers. A release of a re-enrich halt checks the enrichment version too. Operator only,
named sources, never on deploy, refused on a halted or disabled source.

**Enrichment retry** (ADR 0044) is the scheduled part: a chunk quarantined because enrichment failed is
re-derived the same way and tried again after base, 2x, 4x ... and given to a person (`health =
review` in the ops view) after the last attempt. It retires nothing live except the stale predecessor its
own crawl meant to replace, so it is never halted. Per-run and per-tick caps stop a corpus-wide outage from
becoming a retry storm. It runs on the GLOBAL worker only.

**A halted run stores nothing** — not the new hashes, not the etag, not
`last_changed_at`. It records `ingestion_runs.halt_reason` and
`ingestion_runs.proposed_diff` for review, and sets
`sources_registry.status = 'halted'` so the next crawl and `readyz` can see it. Storing the hash would make the next crawl see "unchanged"
and lose the change permanently; storing nothing without recording the halt
would re-halt on every crawl with no one told. Both failure modes are silent,
which is why the halt is a reviewable state and not a retry.

**A run that outlives its time budget ends as `error: timeout`** (`run_ingest_bounded`, deadline = the queue's
`ingest_job_timeout_seconds` minus `ingest_timeout_margin_seconds`). Without it the queue cancels the task,
`CancelledError` is not an `Exception`, nothing is recorded and the run reads `pending` forever (found
2026-12-07 on the 60-page Travelers guide). A timed-out run stores nothing and is not retried by the queue.

An **explicit withdrawal statement** is an insert with its own effective date
and indexes immediately. It is not an absence and does not wait.

## Chunking

| Content | Strategy |
|---|---|
| Prose | 512 tokens, 64-token overlap, break on headings first |
| Tables | One chunk per row, carrying the header row and the caption |
| Large tables | Also one block chunk for "what does this table cover" |
| SOPs | One chunk per rule. Never by size |
| Lists | Keep the stem with every item |

A table with a second label column (a bold "Segment" beside "Business Type") carries the segment on every
row chunk: the segment is the group the short rules beside the labels enclose, never a midpoint. A row
label that only qualifies its segment ("except Pipeline Operations") is read with it ("Oil and Gas except
Pipeline Operations"); no other label is changed, and neither is a chunk's path or slot (ADR 0036).

`structural_path` is written at chunk time and is what makes a citation
useful. A citation to "page 12" is nearly useless; "§3 > Table 2 > row 14" is
checkable.

## The twelve questions asked of every document

1. Who published it, and is that the carrier or an intermediary?
2. Which carrier entity — group, company or program?
3. Which country's regulatory regime?
4. What date is it effective from, and is that stated or inferred?
5. Does it supersede a named prior version?
6. Which jurisdictions does it speak to, and in which mode?
7. Which lines of business?
8. Which classes, and in whose code system?
9. Is this appetite, underwriting guideline, rate information or marketing?
10. Is any part of it conditional ("subject to", "may", "case by case")?
11. Is it public, or was it sent to one agency?
12. What is the confidence that each of the above is right?

Question 12 is the one teams skip. Without it there is no way to rank two
contradictory sources.

## Crawling

Discovery uses six signals: URL path, anchor text, link context, page title,
heading structure, MIME type. URL plus anchor makes a page a **candidate**;
content confirms. Never classify on URL alone — `/agents/resources/` holds
appetite guides and holiday schedules alike.

Respect `robots.txt`. Back off on 429 and 5xx with jitter. Three consecutive
failures marks the source `degraded` and raises an alert; it does not retire
content. An auth-walled page that starts returning a login form is a source
failure, not an empty document — detect it by content shape, not status code.

**The one-time fetcher** (`ops/fetch_sources.py`, ADR 0045) takes the active and degraded GLOBAL
sources of carriers an operator names, never all. A generic User-Agent (`Aravali-fetcher/0.1`), a
delay per host, a byte cap and a timeout; `%PDF-` checked before anything is stored. Every request
is a `crawl_attempts` row and the batch never stops on one source. Failure buckets: 403/451 →
`blocked` at once; 404/410 → `degraded` at once if the source never had a document, else a strike;
a timeout, reset, 5xx or any other status, bytes that are not a PDF or over the cap → a strike;
three strikes → `degraded`. A robots disallow is recorded (`robots_allowed = false`) and is not a
strike. An `html` source is recorded `unsupported_format` and not requested while `html_enabled` is off (the default); on, it is fetched and ingested like a PDF, the format switch applying to every html source, never to one carrier (ADR 0045, addendum 2026-12-10). The upload API stays PDF-only. Fetched bytes go
through `start_global_run`, the same path as `POST /v1/ingest/global`. No retry inside a run: the
next run is the retry.
