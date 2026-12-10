# ADR 0045: the GLOBAL source list, its loader and a one-time fetcher

Status: **proposed, 2026-12-08.** The rulings in it are the owner's; the write-up waits for review.

## Context

`ops/global_sources_v2.csv` lists 132 GLOBAL sources from 27 carriers. Sources had been registered
one at a time, through `POST /v1/ingest/global`, with only a URL and a carrier.

## Decision

- **Carriers come from `seeds/carriers.csv`**, which `make seed` loads: 25 carriers, aliases only
  where the owner ruled (PHLY). The loader resolves every carrier the CSV names, in any wave, before
  writing anything, and refuses an unknown or ambiguous name. It never creates a carrier. Pathpoint is
  a marketplace: its rows are `parked` with no carrier. Intact Ocean Marine and Intact Specialty are
  carrier Intact Insurance with a `division`; Nationwide E-Risk is Nationwide, division E-Risk.
  Coterie, SageSure Commercial and US Assure wait for a ruling.
- **The loader** (`ops/load_sources.py`, global role, one transaction, `--carrier` or `--parked`)
  upserts on the URL without its fragment among sources not disabled, which is the index of migration
  0029. A disabled twin is never matched. An existing source gets its metadata only: etag,
  last_modified, last_crawled_at, status and consecutive_failures belong to the crawler. A source
  registered under another carrier is refused, not repointed. The loader refuses to run while any
  source still serving has a URL fragment.
- **Notes are not scope.** `lob_hint`, `jurisdictions_hint` and `source_note` are for a person; a
  document's scope comes from the document. `market` is for display only (VERIFY). A test walks
  core/enrichment, resolution, retrieval and ontology and fails if any of them names these fields.
- **The fetcher** (`ops/fetch_sources.py`) is one-time and never scheduled; `--carrier` is required.
  Buckets: blocked (403/451), gone (404/410, degraded at once without a document), and three strikes
  for everything else. HTML is recorded `unsupported_format` and not requested. Rules are in
  docs/04-ingestion.md.
- **The ops view** counts three coverage gaps apart: `blocked`, `unsupported_format`, `parked`.

## Not done

- No `market` in a citation. `sources_registry` is not readable by agency roles (migration 0011:
  portal URLs and halted diffs). Showing it needs its own decision.
- HTML parsing is on a switch (see the addendum). No conditional requests (ETag/If-None-Match): a fetch of unchanged bytes is a
  Gate 1 noop.
- No `blocked` → `active` path. A blocked source is not fetched again until an operator moves it.

## Addendum 2026-12-10: HTML is a format switch, not a per-source list

`core/parsing/html.py` reads a server-rendered page into the same blocks the chunker already takes.
`Settings.html_enabled` (default off) is the one switch, for the FORMAT: on, every source registered
`expected_format = html` is fetched (robots, identity and limits unchanged) and started as html; off,
it is recorded `unsupported_format` and never requested. No carrier or source is named anywhere.

- The upload API stays PDF-only: `GlobalRunRequest.html` is set by the fetcher and is in no API schema;
  `_check_pdf` lets html bytes through only when the switch is on, the caller said html, and the bytes
  are html. Test: `test_html_bytes_pass_the_trigger_only_from_the_fetcher_and_only_when_enabled`.
- `unsupported_format` in the ops view now means an html source with NO document. One that has a
  document is judged like any other source (`no_rows` and the rest).
- A page is one synthetic page; a table row is one line, so a table becomes prose, not appetite rows.
  Whether html yields appetite rows at all is measured by ingesting one source with the switch on, not
  assumed (docs/verify.md).
