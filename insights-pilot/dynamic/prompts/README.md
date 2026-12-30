# Prompts used by the dynamic reader

Every prompt the reader sends is one file here. Code never holds prompt text: it calls
`prompts.fill("<name>", ...)` (or `prompts.load` for one with no slots). To improve a prompt, edit only its
file. Each reply stores the version of every prompt that produced it (`<name>-<hash>`), so an edited prompt
counts as a new reader version and its replies are never mixed with old ones; a cached reply is reused only
when its recorded versions equal today's files.

Slots are written `{{name}}`. A missing or unknown slot is an error, never a silent blank.

A part used by more than one prompt lives once in `shared/` and is pulled in with `{{include:shared/<name>}}`.
The version hash is taken after the include is expanded, so editing a shared part makes a new version of every
prompt that uses it.

| File | Sent by | When | Slots |
|---|---|---|---|
| `system.txt` | every call | the system turn of every reader call | none |
| `survey.txt` | `dyn_read.py survey` | once per document: whole text layer + pages 1-2 as images | carrier, lines, pages, text |
| `legend.txt` | `dyn_read.py legend` | once per document that has a key: the page(s) that print it, as images + text | carrier, entries, pages, text, title |
| `legend_roles.txt` | `dyn_marks.py roles` | mark roles, step 1 (owner, 2026-12-29), a survey nothing downstream reads: once per document that has a key, asked 3 times (Haiku 5.5, 2 of 3): the key page(s) as images + their text, the whole document's text layer, and the marks the v11 page reads wrote in cells; for every mark: role (level / adds_line / adds_condition / footnote / other / not_explained), adds (line codes), condition, scope with its quote; examples written with X | carrier, cell_marks, codes, document, entries, pages, text, title |
| `territory_check.txt` | `dyn_read.py terr` | once per document with any territory claim (every claim is sent since v8): each claim on its page; says what it covers and whether its code is right (`code_right` yes/no, v5; `unnamed` = limited in some states not named, stored as US-SOME, v6; temperature 0, v6, refused by Haiku 5.5 and dropped; v9: Sonnet 5.5, asked 3 times, 2-of-3 majority, effect `insured_condition` = a condition on who the insured is, never territory; v10: also each passage or fact tag from the page reads not judged already, worded as "the passage ..."; the agreed answer decides level and effect; v13: a place named only for one example, past account or case is not_territory) | carrier, claims, pages, title |
| `page_read.txt` | `dyn_read.py read` and `read2` | once per page (read2: a second read of pages with marked tables); v12 (mark roles, step 2, 2026-12-29): a cell showing more than one mark gives each apart, joined by " \| " | carrier, codes, legend, lines, page, pages, params, text, title |
| `settle.txt` | `dyn_read.py settle` | per page with leftover text, failed quotes, or cells two reads disagree on or cannot place; v12: multi-mark cells as in page_read | carrier, disagree, failed, legend, leftover, page, pages, text, title |
| `page_reread.txt` | `dyn_read.py reread` | a page whose first reading missed text or returned an empty table: the page_read prompt word for word, then what was missed | carrier, codes, legend, lines, missed, page, pages, params, text, title |
| `column_lines.txt` | `dyn_read.py colines` | once per document with marked tables: which line each mark-column header is; v12 (mark roles, step 2, 2026-12-29): codes = the column's own lines only, a line the header says a mark in the cells adds goes apart in added_by_mark (report only; the join uses the step-1 roles); examples written with X, Y, Z | carrier, codes, columns, lines, title |
| `section_lines_check.txt` | `dyn_read.py seclines` | once per document with section-level line claims: each claim read again where it stands | carrier, claims, pages, title |
| `document_lines_check.txt` | `dyn_read.py doclines` | IAT faults, fault 1 (owner, 2026-12-31): once per document whose profile names 2 or more lines, asked 3 times (Haiku 5.5, 2 of 3): for each line, whole_document / part / not_a_line, with the survey's section headings and the pages the lines are named on (plus page 1, at most 4); used by the build only under tag v15 or DYN_DOC_LINES=1 | carrier, claims, pages, sections, title |
| `param_types.txt` | `dyn_eval.py types` | report only: a guide's parameter names against the pilot's 9 fixed types | names |
| `judge.txt` | `dyn_eval.py` (every judgement: answer steps, rejudge_*) | test side: one call per answer, Kimi K2.5, temperature 0; the pilot's judge prompt word for word plus one sentence on answers that open with "Not stated in the passages." (owner, 2026-12-22) | candidate, evidence, question, reference |
| `question_keys.txt` | `dyn_list.py keys` | search side, step 3: once per question, asked 3 times (Haiku 5.5, 2-of-3 per key): is it a list question, and its carriers (from the pool's own carrier fields), line codes and scale levels, and a carrier's own printed levels (the legend meanings its marks carry, filled at run time from the reader's outputs); and (segment key, owner 2026-12-22) the sections it asks for, from each carrier's printed sections on its marked grids (carriers with two or more, filled at run time from the assembled guides; examples written with X); no topic key | carriers, lines, own_levels, question, sections |
| `row_pick.txt` | `dyn_list.py pick` | search side, row pick (owner, 2026-12-23): for a question that gets a list, every row of the list (no cap) in numbered batches of 40, each asked 3 times (Haiku 5.5, a row kept on 2 of 3): which rows fit the whole question; each row shows name, heading (said to be no part of the name), marks with the guide's own meaning, carrier and page; `listed` is the list passage's own description; examples written with X | listed, question, rows |
| `coverage.txt` | `dyn_cover.py check` | search side, coverage check (owner, 2026-12-29): once per question, asked 3 times (Haiku 5.5, acted on when 2 of 3 give an action): the question's parts, the passages that state each, covered / partly / missing, and for a part not covered expand <passage>, search <own text> or none; the passages numbered as the answerer sees them; examples written with X; round 2 (owner, 2026-12-29): also the passages no part needs (only those may make room) and, per search, the carrier (from the pool's own carrier fields, filled at run time) or any | carriers, passages, question |

| Shared part | Used by | What it fixes |
|---|---|---|
| `shared/scale.txt` | legend, question_keys | the shared appetite scale and how a printed meaning is placed on it |
| `shared/territory.txt` | survey, page_read, territory_check | applies / excluded / limited, what is not territory, the state codes |

The only fixed meanings in these prompts are the shared vocabulary (state codes, line codes, the appetite
scale writes / refers / does_not_write / not_stated / not_appetite, and the territory effects applies /
excluded / limited), defined in `../vocab.py` and `shared/`. Everything else (parameters, legends, sections,
scope) comes from the document.
