# ADR 0052: the page reader in live ingest, for silent documents only (owner)

Status: **accepted by the owner** (plan 2026-12-12, P2; ruling 2026-12-13). Follows ADR 0050 and 0051.

## The rule

The page reader (`sections` + `legend`, ADR 0051) runs inside an ingest or re-enrich run, behind a gate,
and its verified rows become the document's appetite rows only under codes a named human confirmed.

- **The gate.** `reader_ingest_enabled` (Settings, default **off**) AND the document is GLOBAL AND the
  pattern path drafted not one appetite row for the whole document (a "silent" document). Anything
  else is left byte-identical: no model call, no read of stored replies, no change to any chunk or row
  (`test_a_document_the_pattern_path_reads_is_identical_with_the_reader_on_and_off`). Silent documents
  only, until a parity report (P5) and the owner decide otherwise.
- **A row needs a confirmed code (owner ruling 2026-12-13).** With no line named by the run
  (`Context.lobs` empty), the reader's line is the PRINTED text, not a code. A verified row is written
  once per code a named human confirmed for that printed line on THIS document: looked up by
  `(document_id, page, wording)` in `document_legend_entries` kind `lob` (its `code` plus the
  `legend_entry_codes` rows, migration 0043). No confirmed code: no row, counted in the run's
  `reader_counts.rows_no_code` and the batch signal `reader_rows_no_code`. Never a mapping in code,
  never a model's guess, never `wording.LOBS`.
- **The queue.** The reader's legend, heading and lob candidates go into `document_legend_entries`
  like W1's (ADR 0050): in the run's own transaction, after the halt checks, GLOBAL only, level and
  code NULL. That is how a printed line reaches a person to confirm.
- **Several codes for one line.** One printed line can name several lines ("GL, AL, Umbrella &
  Excess"). `confirm_lob_entry_codes(entry, codes[], reviewer)` sets them once; each is an FK to
  `lines_of_business`; no ingest or agency role can set one. The single-code `confirm_lob_entry`
  is unchanged. `ops.confirm_legend confirm ENTRY CODE [CODE ...]`.
- **Confirmations are per document.** A new document (new bytes) has none until a person confirms
  again (ADR 0050); codes are read only when the source's latest document IS these bytes. After a
  confirmation, rows appear through a `re_enrich` on the same bytes: stored replies (no model call)
  plus the confirmations (`test_after_confirmation_a_re_enrich_writes_one_row_per_code_with_no_model_call`).
- **Levels stay unknown.** The level table is empty on this path: no level from the model, from
  `wording.LEVELS` or from the CSV. A level comes only from a confirmed legend entry (P4).
- **Order.** Gate (no IO) -> a short read session: stored halves for `(raw_hash, reader_version)` and
  the document's confirmed codes -> model calls for the MISSING halves only, no session open (page
  images rendered only for those pages) -> the new halves stored in their own short transaction
  BEFORE the apply transaction (a run that halts still keeps them; ADR 0051) -> embed -> apply.
  `core/reader_run.py` orchestrates; `core/enrichment/reader_ingest.py` is the pure part.

## Provenance

A reader row's `appetite_rows.provenance` carries `extractor: "reader"`, `reader_version`,
`level_source`, `review_reason` and `lob_text` (the printed line), set from `AppetiteDraft.reader`, which
is empty on every pattern-path row: those rows are written exactly as before (no new key). The page is
the row's `page_start`.

## The reader version in the version checks (invariant 3)

`ingestion_runs.reader_version` and `reader_counts` (migration 0044), NULL together when the gate did
not open. Compared like the parser and normaliser versions:

- a release whose run reads under another reader version than the approved halted run is
  `release_drift` and stores nothing (ingest and re-enrich `_drifted`);
- `rebaseline_same_versions` refuses only when parser, normaliser AND reader version are all unchanged:
  the same bytes under a new reader version is a re-baseline;
- `re_enrich`'s own refusal (`<mode>_versions_differ`) still compares parser and normaliser only: a
  re-enrich under a new reader version is how that version is applied to a silent document.

## Signals

Printed after every batch: `reader_pages_unread` (sources whose last `ok` run's reader left a page
unread), `reader_rows_no_code` (verified rows with no confirmed code, summed over those runs) and
`reader_rows` (live appetite rows whose provenance says `extractor = reader`).

## Not done

- Pattern documents: the reader does not run on them (P5 parity first).
- A level for a reader row (P4: confirmed legend entries).
- Carrying a confirmation to a new document revision: never pre-filled (ADR 0050).

## Addendum 2026-12-16: P5 parity report (class level), owner decision pending

The question: on documents the pattern code reads today, does the page reader find what the old rows hold?
Measured read-only, no database write. Stored replies are Haiku 5.5 (`extract`), pages that failed once were
asked again. Levels are NOT compared: 0 reader entries are confirmed except part of Penn (6 of 11 groups).

**Classes, 31 pattern documents (20 Hartford state guides, 6 Chubb, 2 AmTrust, biBERK, CNA, Travelers).**
"Found" is the share of the old rows' distinct class names the reader also verified on the page text.

| Result | Documents |
|---|---|
| At least 95% found (wrap rule on) | 23 of 31; 22 with it off |
| Below 95% | Hartford CO 91%, GA 93%, AR/LA/OK/TX 94%, CA 95% (rounds up), NJ 73% and IA/KS/MO/NE 88% (a second read gave 100% and 95%: random), Chubb copy 6 at 90%; the Chubb portal guide cannot be compared by name (old rows hold its numeric code as the class) |

The same documents read by Haiku 4.5 gave 21 of 31, two Hartford guides read EMPTY (0%) and three Chubb
small-business guides at 45-49%; 5.5 recovers all of them. CO and GA lose 7-9% on a garbled text layer: the
model flags the names `uncertain` and verification rightly refuses them (not a prompt problem).

**Wrap rule (`label_wrap`, off in live), 79 documents the reader runs on.** Rule off against on, stored replies
replayed: 0 documents lose content, 33 gain, 46 unchanged; 240 section-chunk lines gained, grid cell hits +242,
rows verified +284, rows written 0 (nothing confirmed). The AmTrust BOP guide goes 84% to 99% (50 wrapped
labels proved). Before `wrapped_reason` was fixed (ADR 0055 addendum) 7 documents lost content.

**Failed reads.** Retry once (`reader_read_attempts`, 2): Penn 15 of 17 failed pages recovered, 7 of 7 on four
comparison documents.

**Not covered, so no document is switched on this report:** (1) levels, which need confirmations; (2) text-status
tables ("Y Y Y N/A") and letter-mark keys, which have no reader rule; (3) CO and GA text layers; (4) the 80
Travelers classes only the reader found were not checked. The pattern path stays for these 31 documents
(this addendum changes no code path); the reader still runs on silent documents only.
The measuring scripts were scratch work and are not in the repo; a repeatable `ops` report is a follow-up.
