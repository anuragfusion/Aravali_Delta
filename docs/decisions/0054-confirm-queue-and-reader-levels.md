# ADR 0054: the confirm queue, and reader levels from this document's confirmed entries (owner plan P4a)

Status: **built for owner review** (plan 2026-12-13, P4a). Follows ADR 0050, 0052 and 0053.

## W2: the confirm queue (`ops/confirm_legend.py queue | confirm-group`, `ops/legend_queue.py`)

- **What is queued.** Every UNCONFIRMED entry (`confirmed_by IS NULL`) on the latest live document
  (`superseded_by IS NULL`, highest revision) of each GLOBAL source. A superseded document's entries are
  never offered: they would be confirmed again on the new document anyway (ADR 0050, no carry-over).
- **Grouping.** (kind, wording, carrier). The wording is compared after the normalisation the reader's
  own checks use (`vision.norm(normalise(...))`: case, spacing, dashes, punctuation ignored); every entry
  still shows its own printed wording, page, document, entry id, source URL and evidence. The carrier is
  the source's carrier name, compared the same way; a source with no carrier is its own group (`''`).
- **Sort.** By "rows waiting" summed once per document: the latest ok reader run's `rows_no_code` plus
  the live reader rows whose level is `unknown`. It is per DOCUMENT, not per wording: a sort key for the
  person, never a claim that one confirmation unlocks that many rows. Ties by entry count.
- **`confirm-group KIND WORDING VALUE... --reviewer NAME (--carrier NAME | --all-carriers)`.** One of the
  two flags is required (argparse refuses neither and both). `--carrier` confirms the group for that
  carrier only. `--all-carriers` is the person's explicit statement that the wording means the same for
  every carrier; nothing infers it. Each entry is confirmed by its own definer-function call (its own
  `confirmed_by` / `confirmed_at`), all in ONE transaction: an allowlist refusal, a bad level, an
  unknown code (FK) or an entry found confirmed meanwhile rolls the whole group back. Only unconfirmed
  entries are selected, and the definer functions never change a confirmed one.
- The queue prints a ready-to-paste `confirm-group` command per group (`LEVEL` or `CODE [CODE ...]`).

## W3: a reader row's level comes from THIS document's confirmed entries

- `core/reader_run.py` reads, in the same short session as the stored replies and the codes, the
  confirmed `legend` and `heading` entries of the source's latest document, only when that document IS
  these bytes (the same rule as the codes). `core/enrichment/confirmed_levels.level_table` turns them
  into the table `sections_rows` already takes: key `(None, wording.norm(wording))` (no carrier key, so no
  per-carrier table), value the confirmed level, evidence `confirmed_entry:<entry_id>`.
- `seeds/level_words.csv` and `wording.LEVELS` are never read on this path (a test patches both to raise).
- Precedence is unchanged: a verified in-row printed status found in the table, `level_source="status"`;
  else a verified heading found in the table, `level_source="heading"`; else `unknown` with the existing
  review reason. Rows carry `level_evidence` in provenance only when a level came from an entry (rows
  without one are byte-identical to P3).
- One table for both steps: a status that matches a confirmed HEADING wording of the same document also
  gets that level (the brief said "legend wording" for the status; the existing precedence uses one table
  and this ADR keeps it). A wording confirmed with two different levels on one document gives no level.
- Confidence of such a row: `Settings.confirmed_level_confidence` (0.9, the plain-reading value of ADR
  0027). The table is not part of the reader version: a confirmation never re-reads a page.
- A confirmation changes rows, never chunk content: re-enrich on the same bytes rewrites the rows with
  levels and no model call; the section chunk is superseded with the SAME hash and text (ADR 0053,
  invariant 5), as a code confirmation already does.
- The pattern path is untouched.

## Not done

Mark/symbol keys (a legend entry's `mark` matched to a printed symbol status) and colour swatches (P4b).
Deleting `level_words.py` / `wording.py` (P7).
