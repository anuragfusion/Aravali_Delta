# ADR 0057: switching a named source to the page reader, in two runs (owner)

Date: 2026-12-16. Status: accepted (owner chose two runs reusing re-enrich, the schema edit, and undo).

## Context

P6 moves the 37 pattern sources to the page reader. The reader's gate opens only on a document the
pattern path drafts no row for (ADR 0052, `gate_open`), so a pattern source is never read. Two facts of
the write path shaped the design:

- A re-baseline marks a chunk whose text hash it already holds as seen; its rows stay (`apply.py`
  `_write`). The held chunks are not enriched again (`KnownHashes`), so superseding them inside a
  re-baseline would drop their enrichment.
- A re-enrich re-enriches every live chunk, carries what a model or person wrote, supersedes only a chunk
  whose enrichment or rows changed, and carries its vector (ADR 0044). It refuses a reading with new
  section chunks (`content_differs`) and keeps the 30% halt.

## Decision

1. A per-source switch, data not code: `sources_registry.reader_switched_at` and `reader_switched_by`
   (migration 0047). A CHECK requires both or neither and a non-blank name. Set and undone only by
   `ops/switch_reader.py --reviewer NAME`, a name from `legend_confirmers`; dry run unless `--write`.
   GLOBAL sources only. No carrier is named anywhere.
2. One rule, `appetite_rows.pattern_drafts(chunks, carrier, switched=...)`: a switched source gets no
   pattern draft, so the gate opens with `gate_open` unchanged. The ingest, the re-enrich and the entries
   backfill all call it, never `attach_appetite` directly.
3. Two runs per source:
   - `ops.rebaseline SOURCE --allow-changes`: the reader's section chunks and rows go live. The pattern
     rows stay live on their unchanged chunks, so for a short time both are live.
   - `ops.rebaseline --mode re_enrich SOURCE --allow-changes`: the pattern chunks' rows are gone from the
     new enrichment, so re-enrich supersedes them. Its 30% halt applies; a release is the person's check.
4. The order per source, each step with approval: paid read stored in `reader_replies`; switch; entries
   backfill; the person's confirmations (one chance, ADR 0050 addendum); preview and the per-document
   gate; the two runs; the pending-ops check.

## Guards kept

- The rows guard: a run that leaves a source with rows and none halts (`rows_vanished`), so a switched
  source whose reader writes no row halts and keeps every pattern row. A release does not lift it.
- Invariant 3: the first run is a re-baseline under a new reader version (the last pattern run had none);
  nothing retires by absence in one run.
- Invariant 5: the second run supersedes, never overwrites.

## Undo

For BEFORE the two runs: the preview failed the per-document gate, the switch is cleared, the source stays
on the pattern path exactly as it was. After the runs, undo clears the switch but brings no pattern row
back at once: the reader's section chunks retire only by two later confirming crawls (invariant 3), and a
re-enrich is refused while they are live.

## Rejected

One run (a re-baseline that supersedes held chunks): it needs the held chunks re-enriched, model output
carried and vectors carried inside the re-baseline, about 150 to 200 lines in the core write path of
every ingest. Two runs reuse the tested re-enrich instead.

## Risk

A crawl between the switch and the confirmations would write `unknown` levels. Dev has no crawl schedule
(`ops.fetch_sources` is one-time); in production the switch is set on the day of the runs.

## Tests

`tests/unit/test_reader_switch.py` (5) and `tests/integration/test_reader_switch.py` (7), each named for
its guard. Nine mutations (the switched branch, each of the three callers, the CHECK, the GLOBAL filter,
the read-back, the reviewer list, undo clearing the time) each make a named test fail.

## Addendum 2026-12-16: the preview

The read-only preview (`ops/switch_preview.py`, pattern rows against reader rows per source) is built
(commit e08fe31). On the pilot (AmTrust x2, biBERK, switched by anurag) every document fails the gate:
the reader's grid step places 24, 132 and 0 rows against 504, 1,806 and 1,603. The causes and the
approved design that replaces the grid's mark search are in ADR 0058. The three sources stay switched;
no re-baseline runs until their preview passes.
