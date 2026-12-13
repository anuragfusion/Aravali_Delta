# ADR 0053: one chunk per reader section on a silent document (owner plan P3)

Status: **built for owner review** (plan 2026-12-13, P3). Follows ADR 0051 and 0052.

## The rule

Where the reader gate opened (ADR 0052: setting on, GLOBAL, the pattern path drafted no row), each
section of the stored reply with at least one verified class becomes ONE extra chunk, kind `list`.
Retrieval then finds "class X under line Y" in one short chunk instead of a 512-token prose window.
The prose chunks are unchanged and stay beside it, because they hold context the section does not.

- **Text: verified spans only (invariant 12).** The verified heading, the verified printed line, each
  verified class label (with `: <status>` when its printed status verified in the label's own row),
  each verified condition, and each verified row condition's TEXT alone (only when its class label
  verified). Only newline and `": "` are added by code, and repeated lines are printed once. The
  chunk never says which class a row condition belongs to: that pairing is the model's, not measured. Anything that did not verify is left out. A section with no verified
  class gets no chunk.
- **Verified means what `rows_from_reading` already proves, per section.** Each section is checked on
  its own against every chunk on its page, and an item stands if any chunk verified it (the
  page rule `derive` already uses). `SectionDrafts.classes` (new) lists every class whose label
  verified, with its status if that verified too. It is listed whether or not the section has a line,
  so a section with no printed line still gets its chunk; it just gives no row. Nothing that
  existed before changes: rows, counts and the unverified list are as they were.
- **Kind `list`.** It is in the 0005 CHECK and in `required.py` (needs `page_start` and
  `jurisdiction_mode`). No migration. `find_doc_scope` never takes a `list` chunk as the document
  title. Otherwise a section on the title page could become a second "title" and take the scope away
  from every prose chunk. It still inherits the title like any chunk.
- **Citation (invariant 11).** Source, `page_start` = the section's page (the ledger has no
  `page_end`; a section never spans pages), and `doc_version_id` as for every chunk.
- **Slot key.** `Reader section > p<page> > key:<slug of verified heading> > line:<slug of verified
  line>|<n>`. It is built only from the page and verified text. `n` counts repeats of that path on the
  document, in the order the stored reply lists them. The stored reply fixes that order, so the key is
  stable from crawl to crawl. It is unique per document by the counter. Prose paths end in `> Text`,
  so they never collide. (A prose heading printed literally "Reader section" would share the prefix.
  Only re-enrich's pre-check reads the prefix, and a clash there refuses; it never writes wrongly.)
- **Enriched and embedded like every chunk.** Tiers 1 and 2 (and tier 3 when the classifier is on)
  run through `enrich_all` with the prose already in the list, so the document scope is the prose's.
  Embedding uses `embed_new` and its vector goes in the same apply transaction. No session is open
  during a model call.
- **Rows.** A reader row (only under a code a person confirmed, ADR 0052) now sits on its section's
  chunk. Before, it sat on the prose chunk that verified it. Identical rows found by several chunks
  of a page are one row. On Arch that is still 12.
- **Codes never change chunks.** The chunk is built before codes are looked at, so a confirmation
  adds rows (a re-enrich supersedes the section chunk with the same hash), never a different chunk.

## Order

Ingest: parse, chunk, enrich the prose, pattern rows, gate, reader (ADR 0052), section chunks with
their rows, enrich the new section chunks, embed, one apply transaction.

Re-enrich: the prose reading is matched to the ledger with the section slots set aside, BEFORE any
model call (ADR 0044 holds for the prose). Then the reader runs: from stored replies, with no model
call unless the reader version moved. Then the WHOLE reading, sections included, must be the ledger's.
Otherwise the run is refused `<mode>_content_differs` and a re-baseline applies it. This amends ADR
0052's "a re-enrich under a new reader version is how that version is applied". That still holds when
the sections come out the same, and a re-baseline is needed when they do not (re-enrich never
retires a chunk). Switching the setting off after section chunks went live is refused the same way.

## Versions (rule 9 of the brief)

`CHUNKER_VERSION` is **not** bumped. It governs the pattern path's chunks, which are byte-identical,
and bumping it would re-stamp every document. The section chunks are governed by the reply and by the
code that builds sections. So the run's `reader_version` is now `<reply key>+s1`:
`version_for(cfg)` (the `reader_replies` key, unchanged, so replies are still reused) plus
`SECTIONS_VERSION` (`core/enrichment/reader_ingest.py`). Why the suffix is needed: a document read by
P2 with the gate open has no section chunk. A crawl of the same bytes is a `noop`, and a re-enrich is
refused because the reading now holds sections the ledger does not. Without a new run version, a
re-baseline would be refused too (`same_versions`), so the document could never get its sections.
With it, a re-baseline of those bytes runs with no model call
(`test_a_document_read_before_section_chunks_gets_them_by_a_re_baseline_with_no_model_call`). Any
later change to how section chunks are built bumps `SECTIONS_VERSION`. The reader rows' provenance
carries the same version.

## Evidence (Arch wholesale, recorded reply)

The reply has 12 sections, and 10 of them get a chunk (6 on page 2, 4 on page 3). The two without one
(p3 "Broad range of sectors focused on U.S. domiciled risks" and p3 "Large to mid-sized hospitals and
healthcare systems") have no verified class. Two printed lines verify, the same two that ADR 0052
queues. A second ingest of the same bytes makes zero model calls and gives identical chunk hashes.

## Known limit

A row condition's text is verified on the page, and its class is verified to be in the section. Its
attachment to THAT class is the model's, not measured. On Arch the reply pins section-wide limits
("Excess: Limits up to $25M") to the first class. So the chunk prints the text alone and never the
pairing (owner-level choice 2026-12-13: a statement the code did not measure is not published). A
geometric check (the condition in the label's row) would need its own rule and is not built.

## Tests

`tests/unit/test_reader_sections.py`, `tests/integration/test_reader_sections.py`,
`tests/unit/test_doc_scope.py::test_a_reader_section_list_chunk_is_never_the_title_but_inherits_it`.
The pattern path stays identical with the reader on and off
(`test_a_document_the_pattern_path_reads_is_identical_with_the_reader_on_and_off`,
`test_a_pattern_document_gets_no_section_chunk_with_the_reader_on`).
