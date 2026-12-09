# ADR 0047: spec and code drift, one rule

Status: **owner ruling 2026-12-09.** Found by a sweep of every named concept in `docs/` and the ADRs
(enum value, status, mode, field) against `core/`, `api/`, `migrations/`.

## The rule

A thing in the spec is **built, or removed from the spec**. There is no third state. A comment that
says "not implemented" is not enough: a spec that lists what is not built reads as built. That is how
`ambiguous` and `shape_unknown` were believed to exist.

A thing removed from the spec gets one line here: why it was not built.

## Three buckets

### 1. Two names for one thing: one name, both sides (done 2026-12-09)

| Spec said | Code says | Kept | Where changed |
|---|---|---|---|
| `scope: ambiguous` | `unresolved_notes` | `unresolved_notes` (ADR 0046) | ADR 0028 |
| `has_negative_signal` | `documents.can_express_decline` | `can_express_decline` | ADR 0041 |
| `carrier_label` | `raw_label` | `raw_label` | ADR 0028 |

### 2. Not built, makes an answer less complete, not wrong: build, in the backlog

`size_bands` kinds (`tiv_per_building`, `power_units`, `employees`, `currency`), `size_segment`,
`completeness_note`, `meaning_text`, the conditionality kinds (`state_guidelines`,
`underwriter_referral`, `size_limit`), the document-level `lob_scope`. They stay in ADR 0028 / 0041 as
the target. `PLAN.md` carries them under "Backlog: ADR 0028 extraction schema" so the list of what is
not built lives in one place that the spec points at.

**Review date, owner ruling 2026-12-09: after Wave 2 ships.** On that day each item is either built or
removed from ADR 0028 / 0041 with a line under "Removed from the spec" below. The backlog is where
"never" lives, so the date is the rule, not the size. `status_rows` (docs/07: exact SQL on
`carrier_jurisdiction_status`) joins this bucket: nothing reads that table, which is also why
withdrawal handling (PLAN D2, open item 1) and `paper` are unbuilt. Same date.

### 3. Not built, gives silence a place to go: fixed first

`review_reasons` on a statement. A field that cannot carry a review reason has no way to say "I do not
know", and the reading is then dropped without a trace. This is the family behind the confidently wrong
answers. ADR 0046 closed it for notes (`unresolved_notes` carries its own reason, the row stays live).
**Open:** the same for a row whose own reading is uncertain (a cell, a mapping). Needs a plan before code.

## Not a gap

`wrong_loa` / `no_license` flat strings (replaced on purpose by three placement fields, ADR 0029);
`crawl_runs`, `doc_versions`, `expires_on`, `extract_predicates` (old names, `docs/02-schema.md` says so).

## Removed from the spec

Nothing yet, and that is a fact to read plainly: so far the sweep moved names and added dates, it has
removed no claim. Every bucket-2 item is built or removed on the review date above; a removal adds its
line here with the reason.
