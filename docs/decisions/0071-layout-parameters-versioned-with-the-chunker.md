# ADR 0071: layout parameters are versioned with the chunker, not read from Settings (2026-12-11)

> Merge note (2026-12-29): this record was ADR 0051 on the shubham line and is ADR 0071 on the merged line (docs/decisions/RENUMBERED.md). Its code was left out of the merged line, superseded by the insight-ingestion plan; the record is kept as history.


Status: **accepted on branch `shubham`, 2026-12-11; final when merged to main.** Decides parser plan
D7. Amends CLAUDE.md §3 (`config/`) and §4 (config via Settings) with one pointer each, here.

## Two rules that disagree

CLAUDE.md §3 says `core/config/` is "the only place a literal threshold lives", and §4 says no
literals for thresholds or limits outside Pydantic Settings. Settings read the environment: any field
can be overridden by an environment variable, with no code change and no version change.

A layout threshold decides how a page becomes chunks. A different value gives different chunk text
for the same bytes, so a different `chunk_hash`. If an environment variable could change one:

- the next crawl of unchanged bytes would replace or insert chunks with no `CHUNKER_VERSION` bump, so
  no re-baseline: the delta engine would halt on 30%, or, under it, churn the ledger silently;
- two processes (a worker and a re-derivation, or dev and production) would read one document two
  ways, and nothing would say which;
- the golden tests run on the defaults in CI and would pass while production reads otherwise.

`CHUNKER_VERSION` exists so that a change in chunk output for the same document is a version and a
re-baseline (`core/chunking/version.py`). A threshold outside its reach breaks that promise. In
practice the chunker's thresholds already live as module constants, not in Settings (`_BODY`,
`_HEADING_MAX`, `_LINE_TOL` and `_PARA_GAP` in `core/parsing/prose.py`, moved there from `chunk.py`
on 2026-12-11; `BOILERPLATE_SHARE` and `CARRY_TOL` in `document.py`, the point
distances in `matrix.py` and `legend.py`), so the rule and the code already disagree. This ADR makes
the exception explicit and guarded.

## Decision

1. **Parameters that change chunk output for the same bytes are not Settings.** They live together in
   one parameter module in `core/parsing/` as a single frozen value, with a comment per value saying
   what it measures. They are never read from the environment.

2. **They are pinned to the chunker version.** A unit test holds a hash of their values beside
   `CHUNKER_VERSION`. Changing any value fails that test until `CHUNKER_VERSION` is bumped and the
   pinned hash updated, which also produces the golden diff someone approves and the re-baseline.

3. **Everything else stays in Settings.** Operational limits, batch sizes, timeouts, the halt fraction,
   `rows_fell_ratio` and model choices do not change chunk text, so §3 and §4 apply to them unchanged.

4. **Existing constants move one rule at a time.** A threshold in `core/chunking` moves into the
   parameter module when its rule moves onto the document profile (ADR 0070, decision 5), not
   before, so each move is one change with its own diff.

## Rejected

- **Keep them in Settings, with a startup check against the approved values.** Two places to change
  and a check to keep in step; and a value overridden in one process still reads documents
  differently until someone notices the refusal.
- **Append the parameters' hash to the version string itself.** It guarantees the same, but changes
  the stored `parser_version` format that runs compare for "already read under this version"
  (ADR 0040). The pinned test gives the guarantee without that.

## Built

The parameter module arrived with the first rule that needed new values: column reading (parser plan
F4, chunker c11). `core/parsing/params.py` holds `LayoutParams` (the gutter width in line heights, the
minimum two-sided lines, the minimum characters per side), and
`tests/unit/test_layout_params.py` pins `params_hash()` to `CHUNKER_VERSION`. Slanted type (parser
plan F6, chunker c13) added two: the largest reported angle a level line can have, and the share of a
real turn's box height under which a run counts as level. F4b (chunker c14) added one: how many line heights apart
a left and a right line may sit and still count as side by side. The older constants in
`core/parsing/prose.py` (`_BODY`, `_HEADING_MAX`, `_LINE_TOL`, `_PARA_GAP`) move here when their rule
changes (decision 4).
