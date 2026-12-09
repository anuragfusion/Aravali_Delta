# ADR 0048: the shape a document was read as, and the rows guard

Status: **owner ruling 2026-12-09.** Builds on ADR 0047 (drift), ADR 0040 (re-baseline), ADR 0044
(re-derivation). Step 1 of four: detection, record, alarms. The reader (step 4) comes last.

## Why

45 documents of 14 carriers were ingested with every run `ok` and produced 0 appetite rows, and nothing
said so. A BHS healthcare guide whose section headings carry the level ("TARGET CLASSES", "LIMITED
APPETITE", "NOT IN SCOPE") became one live `prose` chunk. `prose` is what the chunker emits when it
understood nothing, so "prose, 0 rows" could not be told from "fine". A delta alarm ("rows fell against
the last version") cannot see it either: there was no last version. The failure was there on day one.

## Decisions

1. **Detection, recorded.** `documents.shapes` records, per page, what a reader matched (`matrix`,
   `class_list`) or `none`. NULL means written before the record existed, never `none`.
   `documents.row_count` records the appetite rows the reading drafted.

2. **Only `prose` can be declared. Every other shape is detected, not declared, because a declaration
   would hide a detection failure.** (Owner: "Sirf 'prose' declare ki ja sakti hai. Baaki har shape
   detect hogi, declare nahi — kyunki declaration detection ki failure ko chhupa degi.") When someone
   says "let `class_list` be declared too", it sounds right and is the same hole: a page the reader did
   not match would be marked as understood. The CHECK on `sources_registry.expected_shape` allows
   'prose' alone.

3. **A declaration is a record, and every escape hatch is counted.** A declaration needs a note (what
   was seen), who looked, and when: a CHECK refuses a bare flag. The loader accepts it only from a person
   named in settings (`shape_declarers`), never a model, and with no list given nobody may declare. The
   ops view counts the declared sources (`prose_declared_sources`): 0 rows, alarm, "mark it prose",
   alarm gone is how a hatch becomes a cure, so the number rising is itself a signal.

4. **Three bands, not one threshold** (`core/hashing/rows_fell.py`):

   | Case | Band | Where |
   |---|---|---|
   | first ingest, 0 rows (and not declared prose) | FLAG `no_rows` | ops health |
   | rows fell under `rows_fell_ratio` against the previous document | FLAG `rows_dropped` | ops health |
   | a document that had rows now reads none | HALT `rows_vanished` | the run stores nothing |

   The halt is because a guide with no class in it is not a guide: the carrier did not change, the
   reader broke. A release lifts the 30% fraction only (invariant 3) and does not lift this: it is
   checked in a new revision and in a re-baseline. `rows_fell_ratio = 0.5` is a guess, `# VERIFY:`, to be
   measured after the census.

5. **A flag whose only home is the ops view is not an alert.** 26 runs sat three days there unread, and
   no alerting exists yet. So after every ingest batch (`ops/ingest_stored.py`, `ops/rebaseline.py`) the
   counts are printed to the terminal that ran it: `no_rows`, `rows_dropped`, `shapes_none`,
   `shapes_unrecorded`, `quarantined`, `prose_declared`, a zero included (a line that appears only when
   it is wrong cannot be told from a script that did not run). `rows_dropped` and the `rows_vanished`
   halt join the alerts list in `docs/09-observability.md`.

## Not done here

- No reader. A page no reader matches stays `none` until step 4 (an LLM reads, code verifies the evidence
  span and maps the level from a legend or a table a person fills; `seeds/level_words.csv` stays empty).
- The re-enrich path (ADR 0044) does not run the rows guard: it compares chunks at the same slots and
  rewrites rows, and a re-enrich that lost every row is not caught. Recorded in `docs/verify.md`.
- A second count beside the 30% halt (verdict changes) is still not built.

## Addendum 2026-12-09: the guard also sits on the re-enrich path

A re-enrich (`apply_re_enrich._rows_guard`) counts the live rows now, takes away the rows of the chunks it
would replace and adds the drafts of their replacements (a quarantined replacement retires nothing, so it
counts for nothing). Rows before and none after HALTS `rows_vanished`; a release does not lift it. Tests:
`tests/integration/test_rows_guard_re_enrich.py`. The batch signals gain `retry_orphans`: enrichment-failed
chunks on a disabled or halted source, which the retry cron skips for ever (65 on 2026-12-09).
