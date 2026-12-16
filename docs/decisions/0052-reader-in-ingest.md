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

## Addendum 2026-12-16: first dev re-baseline with confirmed levels (6 documents), owner approved

**What ran.** After the owner confirmed the Penn, QBE and Hartford Healthcare Pro legend and line-of-business
groups (reviewer anurag), 180 scratch Haiku 5.5 halves were stored in `reader_replies` under reader version
`r26370ade07be` (owner approved the write; Penn 158, five QBE grids 22; a stored half is never overwritten),
`worker-global` was restarted on the current code, and `ops.rebaseline` ran Penn and the five QBE grids with
`label_wrap` OFF. All six runs ended `ok`; no halt; the pending-ops list is empty afterwards.

**Predicted vs measured (rows written).** QBE consumer goods 120 / 120, hospitality 60 / 60, manufacturing
550 / 550, real estate 65 / 65, wholesale 92 / 92. Penn 2971 predicted, **3045** written: the prediction took
Penn pages 9 and 14 as unread, and one of the two read on this run (one page is still unread). Appetite rows
before on all six: 0, so no existing appetite row changed. Levels come from the cell colour matched to a
confirmed legend entry, never from the model; 0 rows needed review.

**Halt.** Penn would have halted without the exemption (53 of 140 live chunks, 38%, limit 30%). It ran because
the reader version changed (invariant 3). Nothing else was exempted.

**Penn leaves 36 old section chunks live (checked, not assumed).** Retired: 17 (the replaced ones). The 36
chunks the new read no longer produces were NOT retired: each has `pending_retire_count` 1 and
`first_absent_at` 2026-12-16, which is the two-independent-crawls rule working (invariant 3), not a fault.
Live now: 175 chunks (86 non-section, 53 new section, 36 old section), no slot key twice. The 36 are content
duplicates: 490 of their 524 lines (94%) are also in a new section chunk on the same page; the lines not found
are mostly the glued header "GL, BOP, Prop, Auto, WC", which is deliberately unconfirmed. They hold no
appetite rows (the document had none). Effect until a confirming crawl: a search can return the same class
text twice, once from a chunk with rows and once without. Nothing forces them out; a crawl at least one
interval after the first, under the same parser and normaliser versions, retires them.

**Not yet established.** (1) The owner's check of the sample rows against the printed colours (32 QBE rows have
a cell colour only roughly equal to the legend colour, all listed in the sample). (2) One of the 36 chunks has
none of its lines in a new chunk; not looked at. (3) QBE hospitality, manufacturing, real estate and wholesale:
inserted and retired counts were not read per run (rows written were). (4) Hartford Healthcare Pro writes 0
rows until a line of business is confirmed. (5) The other 73 reader-only documents have no confirmations and
would write no rows.
