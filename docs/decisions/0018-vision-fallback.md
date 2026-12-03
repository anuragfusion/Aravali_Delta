# 0018. Vision fallback for layouts with no deterministic style (prototype)

Status: prototype, not wired into ingestion. Uncommitted work is `core/chunking/vision.py`,
`ops/vision_probe.py` and the image support in `core/llm/client.py`.

## Decision
When the deterministic reader (ADR 0015-0017) reports `no_statements` or quarantines a table, a
vision model MAY read the rendered page. It is untrusted data (invariant 12):

- It returns a fixed JSON shape (legend, tables of label + one value per column, lists).
- Code verifies every row label, column header and legend meaning is in the page's extracted text
  (verbatim, or every token). A value must map to a verified legend meaning (by meaning or key).
  Anything else is rejected and listed, never repaired. Free-text cells are rejected by design.
- Every statement is `needs_review`. A label can be proved; a symbol or colour read cannot. Nothing
  from this path is written live without a person or a deterministic agreement.
- The model call goes through the LiteLLM `extract` task only, with a bounded `max_tokens`.

## Measured (9 pages, Kimi K2.5 via the gateway, 130 dpi, 10-34 s per page)
After the code checks, against the deterministic parser's own result (itself checked by eye):

| Page | Truth | Correct | Wrong | Note |
|---|---|---|---|---|
| AmTrust p1 | 120 | 120 | 0 | |
| Travelers p10 | 60 | 60 | 0 | 1 extra |
| biBERK p3 | 88 | 84 | 0 | 4 missing |
| EMC p4 (by eye) | 150 | 150 | 0 | |
| Chubb p1 | 297 | 36 | 0 | 29 rows rejected: model emitted 12 values for 11 columns; raw reading was 280/297 |
| CNA p2 | 131 | 0 | 0 | legend wording is not in the page text, so nothing verifies |
| BMIC p1 | n/a | 69 verified | n/a | the deterministic result is quarantined and misaligned; by eye the model's rows are right |
| Markel p3, QBE p1 | n/a | 56 / 0 | n/a | Markel is lists; QBE cells are free text, rejected by design |

No wrong statement survived the checks on any page with a trustworthy truth. The checks cost recall,
never precision: that is the intended direction.

## Consequences
- The model sometimes lists the label column as a column (n-1 values): handled. n+1 values (Chubb)
  is rejected, not guessed.
- Not solved: free-text matrices, legends drawn as images. They stay flagged.
- Next step if adopted: a second reading to compare with the first, and a review queue entry, before
  anything is stored. See docs/verify.md for what is unverified.

## Two-read comparison (`core/chunking/vision_compare.py`)
Each page is read twice at different resolutions (130 and 170 dpi). A statement is `agreed` only if
both reads give the same value for the same row and column; a differing value is `disputed` (both
values go to a person); one in a single read is `single`. Titles are ignored in matching because two
reads word them differently. Measured on the nine pages: agreed sets had 0 wrong statements and the
same recall as one read (AmTrust 120/120, Travelers 60/60, EMC 150/150, biBERK 84/88, BMIC 66 agreed,
Chubb 36/297). There were 0 disputes, so this run never showed the comparison catching an error: the
model was consistent with itself. It guards against a one-off misreading; it cannot catch the model
misreading the same way twice. It costs two model calls per page.

## Review fixes (2026-12-03)
- A footnote marker stays with the value ("C**" becomes "Considered (pre-survey required)", an
  undefined marker is kept as "(*)"), so it is never silently dropped. BMIC has 7 such rows.
- A legend name claimed by two entries is refused, and a whole key outranks a single-character token
  of another key ("N" beats a token of "N/A").
- `compare` matches a repeated row and column by order of appearance, so a label that repeats is not
  merged.
- A label must be whole words on the page. The word-order fallback needs the words in order within 40
  words, so words taken from different parts of the page no longer make a label. Cost: Chubb lost 4 of
  36 statements whose header the model composed from two places on the page (rejected, visible).

## Shifted rows (2026-12-03)
A row with exactly as many values as columns always maps one to one. A row one value short maps to
the columns after the first only when the TABLE is of that shape (more rows one short than full
width: the model listed the label as a column). Otherwise it is a dropped cell, and is rejected, because
its values cannot be placed. On the nine pages this changed no result.
