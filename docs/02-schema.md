# Schema specification

**This file is canonical.** It is the only document that defines a column. If
`PLAN.md`, `CLAUDE.md` or another doc names a column differently, this file
wins and the disagreement is a bug — report it rather than picking one.

Postgres 16 + pgvector. This file specifies the tables, the columns that carry
meaning, and the constraints that must exist. Column types are prescriptive;
indexes beyond those named here are your call.

Conventions: `UUIDv7` primary keys, `TIMESTAMPTZ` always, `NUMERIC(14,2)` plus
a `*_currency CHAR(3)` ISO 4217 column for money, `halfvec(1024)` embeddings.
Never `FLOAT` for money. Never a bare timestamp.

## Reference

`jurisdictions` — ISO 3166-2 subdivision code as PK (`US-CA`, `CA-ON`).
56 US rows including DC and the five territories, 13 Canadian.
Columns: `country CHAR(2)`, `name`, `kind` (state/province/territory/district),
`regulator_name`.

There is **no `private_market` column here.** The concept is per line, so it
lives on `jurisdiction_line_rules` and nowhere else. A jurisdiction-wide flag
would exclude North Dakota from "all non-monopolistic states" for General
Liability as well as Workers Comp, which is wrong.

No values are stated in this document. They ship NULL. See `docs/verify.md`.

`jurisdiction_line_rules` — because filing regimes vary **by line**.
PK (`jurisdiction_code`, `lob_code`). Columns: **`private_market BOOLEAN NULL`**, `filing_regime` (prior_approval
/ file_and_use / use_and_file / flex_rating / no_file), `surplus_lines_allowed`,
`diligent_search_required`, `export_list_exists`, `notes`.
A rule stated at jurisdiction level without a line is wrong.
**A missing row for a (jurisdiction, line) is "unverified", exactly like a NULL
column.** Expansion treats both the same: it does not happen. (ADR 0010 C3.)

`lines_of_business` — hierarchical LOB codes, our own namespace.

`class_codes` — `class_code_id UUIDv7` PK, with a unique index on
`(system, code, COALESCE(jurisdiction_code,''), effective_from)`, where
system ∈ {NAICS, SIC, NCCI, ISO_GL, state_wc}. Columns: `description`,
`jurisdiction_code NULLABLE` (state WC codes are state-specific),
`system_version` (NAICS and similar are revised; the same code can change
meaning), `effective_from`, `effective_to`. A `(system, code)` key alone cannot
hold the same code in two states or two versions. Arrays elsewhere
(`vector_store.class_codes`) store `system:code`, e.g. `NAICS:238160`.
**No `parent_code` column.** Hierarchy lives in `concept_edges` as
`narrower_than`, because the hierarchies are not strict trees and the
cross-system mappings (NAICS→NCCI) have no authoritative source. Any mapping
we store carries `confidence` and `source`.

## Carrier

`carrier_groups` → `carriers` → `carrier_programs`. Appetite attaches to
`carriers` or `carrier_programs`, never to the group. `carriers` carries
`country`, `naic_code`, `am_best_rating`, `am_best_rating_asof`, and `aliases TEXT[]`
(other names the carrier is written under, e.g. PHLY; NULL, never empty; migration 0033). Carriers
come from `seeds/carriers.csv` only; the source loader never creates one.

`carrier_jurisdiction_status` — one row per carrier × jurisdiction × line.
Columns: `status` (active/restricted/withdrawn/not_filed/unknown),
`admitted BOOLEAN`, `effective_from`, `effective_to`,
`source_chunk_id`, `confidence`,
**`tenant_id NOT NULL` with no default, and `authority_type`** — because a carrier
may tell one agency something different from its published guide. The GLOBAL
row and the tenant row coexist; resolution picks.

On this table and on `appetite_rows`, `authority_type` is CHECKed to
`('carrier_to_agency','carrier_published')`. **`agency_sop` is not allowed on a
fact table:** an SOP is a recommendation, never an underwriting fact, and a
single rank sort would otherwise let it beat level 2 on the fact (ADR 0010 C1).
`admitted` is nullable; NULL is "unknown", never false.

`appetite_rows` — the normalised grid. Carrier × program × LOB × class ×
jurisdiction × `appetite` (target/acceptable/restricted/declined/not_applicable/unknown) ×
revenue and TIV bands × `source_chunk_id` × `confidence` × validity dates.

`jurisdiction_code` is NULLABLE and `jurisdiction_mode` says why (migrations 0022 and 0023, ADR 0027 and
0028). All five modes fit a row, and one CHECK ties mode, `scope_resolution` and the state together:

| `jurisdiction_mode` | `scope_resolution` | `jurisdiction_code` |
|---|---|---|
| `explicit_inclusion` | `expanded` | a state |
| `all_except`, `explicit_exclusion` | `expanded` | a state (one row per state left) |
| `all_except`, `explicit_exclusion` | `blocked_on_reference` | NULL; `jurisdiction_exclusions` kept so a later verified reference value re-expands it |
| `varies_unspecified`, `unknown` | `unknown` | NULL, and never filled in (invariant 2) |

The two exclusion modes must carry a non-empty `jurisdiction_exclusions`. A guide that names no state still
produces rows, which a state filter never matches and which surface as a coverage gap. `appetite` has six
values: `not_applicable` means the carrier said the line does not apply to the class (neither a gap nor a
refusal). The class is named by `class_label` (the guide's own words) and, when a verified crosswalk exists,
`class_code`; a row needs one of them. `documents.can_express_decline` (NULL, TRUE, FALSE) records whether
the legend can say "declined"; NULL means not computed, never "cannot".

Plus `tenant_id NOT NULL`, `authority_type` and `authority_rank`, under the
same constraints as everywhere else, and RLS. Without them the structured
path reads a GLOBAL-only grid and silently ignores every carrier-to-agency
override — the fastest path in the system would be the one that cannot see
level 2.

### Provenance, which every row and chunk carries

`{value, method, confidence, evidence_span}` per field (`05-enrichment.md`)
needs somewhere to live. One JSONB `provenance` column on `chunk_ledger` and
on `appetite_rows`, plus first-class columns for the three things read on
every request: `page_start INT`, `effective_date DATE`,
`effective_date_is_inferred BOOLEAN`.

These are first-class because citations render them and resolution ties on
them. Adding them later is a migration of a populated ledger.

## Content

`sources_registry` — one row per URL or upload origin.
`url`, `source_type`, `carrier_id`, `tenant_id`, `auth_required`,
`crawl_frequency`, `etag`, `last_modified`, `last_crawled_at`,
`last_changed_at`, `consecutive_failures`, `status`, `robots_allowed`.
`status` is `active`, `degraded`, `halted`, `disabled`, `blocked` (a 403/451: the crawler's
location or a WAF, not the source) or `parked` (registered, never fetched).
From `ops/global_sources_v2.csv` (migration 0034, ADR 0045): `market TEXT[]` (`admitted`,
`surplus_lines`; display only, VERIFY), `market_raw` (as the CSV wrote it, channels like `(MGA)`
included), `program`, `division`, `expected_format` (`pdf`, `html`), and three notes for a person
that no scope, retrieval or resolution code reads: `lob_hint`, `jurisdictions_hint TEXT[]`,
`source_note`. Empty is NULL, never an empty array.
`reader_switched_at TIMESTAMPTZ` and `reader_switched_by TEXT` (migration 0047, ADR 0057): a person
switched the source from the pattern path to the page reader. Both NULL (not switched) or both set with
a non-blank name (CHECK `sources_reader_switch`); undo clears both. GLOBAL sources only.

`page_readings` — a model's reading of one page, or of one document's outline (ADR 0076), kept so
a page is read once per reader version and a re-derivation calls no model. `reading_id` UUIDv7,
`tenant_id` (always `'GLOBAL'`, a CHECK: tenant documents are never read, invariant 16), `kind`
(`outline` | `page`), `page_key` (SHA-256 of the page's numbered runs and marks plus the outline context
it was read with; for an outline, of the document's runs), `read_no` (1, 2, …), `reader_version`,
`reading JSONB` (the reply as validated; never chunk text), `created_at`. Unique on (`tenant_id`, `kind`,
`page_key`, `reader_version`, `read_no`). No UPDATE grant: a reading is never rewritten. RLS: the service
role and the global worker; no agency role sees it.

`documents` — one row per fetched artefact version.
`source_id`, `raw_hash` (SHA-256 of bytes), `content_hash` (SHA-256 of
normalised text), `revision INT`, `superseded_by UUID NULL`,
`fetched_at`, `published_at`, `effective_date`, `mime`, `page_count`,
`storage_key`, `tenant_id`.
Never update a document row in place. Insert the new revision and set
`superseded_by` on the old one.

`document_legend_entries` — what a page's legend or heading says, one row per
statement (ADR 0050). GLOBAL only (`CHECK tenant_id = 'GLOBAL'`); composite FK
`(document_id, tenant_id)` to `documents`. `entry_id UUID` PK, `page INT >= 1`,
`kind` (`legend` | `heading` | `lob`), `mark NULL` (a heading has none), `mark_is_hint`,
`wording` (non-blank, at most 1000 characters), `mark` at most 200, `evidence` (non-blank), `created_at`. `level`, `confirmed_by` and
`confirmed_at` are NULL together or set together: NULL `level` means unknown, and a
level exists only once a named human confirmed it, once. Unique on
`(document_id, page, kind, mark, wording)` with NULLS NOT DISTINCT. Agencies read
GLOBAL rows and never write them; the ingest roles insert the non-level columns only;
no runtime role has UPDATE or DELETE (the owner, used for migrations, has policies to INSERT, SELECT and UPDATE only unconfirmed rows); `confirm_legend_entry()` (SECURITY DEFINER, service
role) is the one writer of `level`.
A `lob` entry is the line of business a section prints (text copied from the page). It never has a
`level` or a `mark`; its confirmed line goes in the separate `code TEXT NULL REFERENCES
lines_of_business (lob_code)` (the only list of codes; an unknown code is refused by the database).
`code` exists only on a `lob`; `level` and `code` are never both set; `confirmed_by` and `confirmed_at`
are NULL exactly when both are NULL. `confirm_lob_entry()` (SECURITY DEFINER, service role) is the one
writer of `code`, once; both confirm functions return `wrong_kind` for the other kind (migration 0041).
A printed line that names several lines may be confirmed with SEVERAL codes (migration 0043):
`legend_entry_codes` (`entry_id UUID NOT NULL REFERENCES document_legend_entries`, `code TEXT NOT NULL
REFERENCES lines_of_business (lob_code)`, PK `(entry_id, code)`; no `tenant_id`: it hangs off a
GLOBAL-only entry). Written only by `confirm_lob_entry_codes(entry, codes[], reviewer)` (SECURITY
DEFINER, service role, search_path `pg_catalog` first), once: it writes every code there and the first
one in the entry's `code` with `confirmed_by`/`confirmed_at`. No ingest, agency or API role has a write
grant; RLS is enabled and forced, the owner may INSERT only for an unconfirmed `lob` entry, and nobody
may UPDATE or DELETE. An entry's confirmed codes are its `code` plus its `legend_entry_codes` rows, read
only when `code` is set (ADR 0052: one appetite row per code; confirmations are per document).

`reader_replies` — a page reader's validated reply, stored once (ADR 0051, migration 0042). The reply
is an artifact like the document bytes. `raw_hash TEXT` (SHA-256 hex of the bytes, CHECK 64 hex),
`page INT >= 1`, `reader` (`sections` | `legend` | `tables`, the last from migration 0048, ADR 0058), `reader_version TEXT` (non-blank), `reply JSONB NOT
NULL` (a saved half: `reading`, `failure`, `prompt_version`), `created_at`. PK `(raw_hash, page,
reader, reader_version)`. **No `tenant_id`**: only GLOBAL carrier documents are read; the agency roles
have no grant at all. The ingest (`aravali_global`) and service roles INSERT and SELECT; no role has
UPDATE or DELETE, so a stored reply is never overwritten (inserts are `ON CONFLICT DO NOTHING`). RLS is
enabled and forced as a second wall. A failed read is never stored.

`chunk_ledger` — one row per chunk version. The source of truth.
| Column | Note |
|---|---|
| `chunk_id` | UUIDv7 PK, generated app-side |
| `lineage_id` | **Identity across revisions.** See below |
| `source_id` | FK `sources_registry` — a chunk belongs to a source, not a revision |
| `first_document_id`, `last_seen_document_id` | FK `documents` |
| `chunk_hash` | see below |
| `stable_path`, `display_path`, `ordinal` | |
| `slot_key` | the replacement slot. See below |
| `text`, `token_count`, `chunk_kind` | prose / table_row / table_block / list / sop_rule |
| `jurisdictions`, `jurisdiction_mode`, `mode_inherited` | |
| `jurisdiction_expression` | the original sentence, kept verbatim when expansion was blocked |
| `jurisdiction_exclusions` | TEXT[] — the excluded set recorded for `explicit_exclusion` / `all_except`; lets a later verified reference value re-expand |
| `quarantine_reason`, `is_stale` | why a chunk is quarantined; set on a live predecessor whose replacement was quarantined |
| `first_absent_at`, `absent_parser_version`, `absent_normaliser_version` | the first confirming-absence observation, so spacing and same-version checks are computable |
| `authority_type`, `authority_rank` | same CHECKs as `vector_store` |
| `provenance` | JSONB, `{field: {value, method, confidence, evidence_span}}` |
| `page_start`, `effective_date`, `effective_date_is_inferred` | |
| `conditionality` | whether the statement is hedged ("subject to", "may") |
| `document_kind` | appetite / guideline / rate / marketing |
| `state` | `live` / `quarantined` / `retired`. See below |
| `pending_retire_count` | |
| `parser_version`, `normaliser_version` | which code WROTE this revision, not which parser last read the source. A re-baseline keeps a chunk whose text did not change as it is, old versions included, so a chunk saying `c1` may have been re-read under every later parser. What a source was last read under is on `ingestion_runs` (`parser_version`, `normaliser_version` of its last `ok` write) |
| `revision`, `superseded_by` | chunk-level, per invariant 5 |
| `first_seen_at`, `last_seen_at`, `retired_at` | |
| `tenant_id` | |

**No embedding columns here.** `embedding_model` and `embedding_version` live
on `vector_store` only. During a cutover one chunk has two vectors from two
models; a single ledger column cannot say which model made which vector.

### Identity, slots and lineage

`lineage_id` is what a chunk *is* across document revisions. `chunk_hash` is
what it *says*. A chunk whose text is unchanged keeps its `lineage_id`, its
`chunk_hash` and its embedding, and only `last_seen_document_id` and
`last_seen_at` move forward. That is how `to_touch` works without re-pointing
`document_id` (an in-place update, forbidden by invariant 5) and without
duplicating the row.

Citations render `last_seen_document_id`, so the fetch date is current.

`slot_key` is what "replaced at the same slot" compares:

- **table_row** — `stable_path` plus the row key, plus an occurrence counter
  when the same key legitimately appears twice (one NAICS code under two
  programs). Without the counter the two rows collide on the unique index.
- **prose** — `stable_path` plus the ordinal *within the heading*. Several
  prose chunks share a heading, so the heading alone cannot distinguish one
  edited chunk from one removed and one added. Within a heading, position is
  the only signal available, and a shift inside one heading is bounded.
- **sop_rule** — the rule's own identifier where the document has one,
  otherwise the heading plus occurrence.
- **list** — a page reader section (ADR 0053): `Reader section > p<page> >
  key:<verified heading> > line:<verified printed line>` plus an occurrence
  counter in the order the stored reply lists the sections.

Unique index is on `(source_id, slot_key)` where `state = 'live'`, not on
`(document_id, chunk_hash)` — the old key could not hold two live revisions
and collided on legitimately duplicated table keys. `state` is the **only**
liveness flag; `retired_at` is a timestamp for rows in state `retired`, never
a filter for liveness.

**Metadata-only change.** When a reference value is later verified and a blocked
chunk can now be expanded, the text and `chunk_hash` are unchanged, so the delta
engine sees nothing. Re-expansion is an explicit re-enrichment run that writes a
new revision (`revision + 1`, `superseded_by`) with the same `lineage_id` and
re-uses the embedding; it is never an in-place update of the ledger.

### `state` and quarantine

A chunk that fails enrichment is written with `state = 'quarantined'`. It is
in the ledger, is not in `vector_store`, and is listed for review.

**A quarantined replacement never retires its predecessor.** The old chunk
stays `live` and is flagged stale. Retiring it would mean one crawl plus one
model error empties the slot, and the system answers "no appetite
established" because an LLM call timed out. That is invariant 6 and
invariant 3 agreeing with each other; the earlier "supersedes immediately"
rule, read alone, broke both.
### `chunk_hash`

```
chunk_hash = sha256(normalised_text || 0x1F || stable_path)
```

`0x1F` (unit separator) is the delimiter, not `||` as a literal. Bare
concatenation is ambiguous: `"ab"+"c"` and `"a"+"bc"` hash identically.
The text is the **normalised** text, the same normalisation Gate 2 uses.

**`stable_path` contains no ordinals.** It is the heading chain plus, for a
table row, a key drawn from the row's own content — `§Eligibility > Table:
Class Appetite > key:NAICS-238160` — never `row 14`. `display_path` keeps the
human-readable form with ordinals for citations, and is not hashed.

This is the whole point of hashing on identity rather than position. Put an
ordinal in the hash and inserting one row at the top of a table re-hashes
every row below it: the diff reports hundreds of new chunks and hundreds
retired, the 30% rule halts the run, and a one-row edit becomes an incident.

A table whose rows have no usable key falls back to hashing text alone, with
the path as metadata only. Golden test required: inserting a row at the top of
a 200-row table produces exactly one new chunk.

`vector_store` — the projection.

| Column | Type | Note |
|---|---|---|
| `chunk_id` | UUID | FK `chunk_ledger`, part of the PK |
| `embedding_version` | TEXT | part of the PK — see below |
| `embedding_model` | TEXT NOT NULL | the model that produced this vector. Lives here only |
| `embedding` | halfvec | dimension is per version, not fixed at 1024 |
| `tsv` | tsvector | |
| `tenant_id` | TEXT | `'GLOBAL'` or an agency |
| `jurisdictions` | TEXT[] | resolved; **empty when the mode is unknown** |
| `scope_resolution` | TEXT NOT NULL | `expanded` (the array is filled), `blocked_on_reference` (empty ONLY because a reference value is NULL: re-run when it is verified, so this is that work queue) or `unknown` (empty and no reference value can change that). A CHECK ties `expanded` to a non-empty array. Replaces the boolean `is_expandable_scope`, which could not tell the last two apart |
| `jurisdiction_mode` | TEXT NOT NULL | see below |
| `jurisdiction_exclusions` | TEXT[] NOT NULL DEFAULT '{}' | the states the chunk's own text names as exceptions, from the ledger row (migration 0042, ADR 0075): a chunk excepting a requested state is returned with that state's matches, labelled `excluded`, and is never in `unstated_chunks` |
| `carrier_id` | UUID NULL | |
| `lob_codes` | TEXT[] | |
| `class_codes` | TEXT[] | |
| `appetite` | TEXT | |
| `authority_type` | TEXT NOT NULL | CHECK in the three values |
| `authority_rank` | SMALLINT NOT NULL | 100 / 50 / 10, derived from `authority_type` |
| `corpus_epoch` | BIGINT | the scope's epoch after the run (or the confirm) that wrote this row |

Primary key `(chunk_id, embedding_version)`. One ledger row can carry several
vector rows, one per generation, which is what makes "both live until cutover"
(ADR 0003) possible at all. With a single-column PK the migration cannot be
run without downtime.

`chunk_ledger` keeps one live row per chunk. Generations live in the
projection, never in the ledger.

Denormalised on purpose: the filter must be satisfiable without a join.

### `authority_type`

```sql
CHECK (authority_type IN ('agency_sop','carrier_to_agency','carrier_published'))
CHECK ((authority_type, authority_rank) IN
       (('agency_sop',100),('carrier_to_agency',50),('carrier_published',10)))
```

Not a free text column. The rank is not independently settable — a row
claiming `carrier_published` with rank 100 is how an override gets forged.

A **stale carrier copy inside a tenant** — a producer uploading a public
appetite PDF into their own scope — is not a fourth authority type. It is not
indexed at all: `chunk_ledger.state = 'quarantined'` with a reason, and the
producer is told GLOBAL already holds that carrier. Inventing a fourth rank
would make "no authority" a value that sorts, and sorting values get used.
The same two columns live on `chunk_ledger`
with the same constraints. On `carrier_jurisdiction_status` and `appetite_rows`
the `authority_type` CHECK is narrowed to the two fact levels (see above).

A stale-copy chunk, and any **level-2 chunk before a human has confirmed it**,
is `state = 'quarantined'` and carries no rank that resolution can see (ADR 0010
D2).

### `jurisdiction_mode`

Lives on `chunk_ledger` (where enrichment writes it) and is copied to
`vector_store` (where the filter reads it).

```sql
CHECK (jurisdiction_mode IN
  ('explicit_inclusion','explicit_exclusion','all_except',
   'varies_unspecified','unknown'))
CHECK (jurisdiction_mode NOT IN ('varies_unspecified','unknown')
       OR cardinality(jurisdictions) = 0)
```

That second constraint is invariant 2 enforced by the database rather than by
remembering. A mode of `unknown` with a populated array cannot be inserted.

**Inheritance on split.** When a document is chunked, the mode is a property
of the *statement*, not the document. A chunk carrying its own jurisdiction
statement gets its own mode. A chunk carrying none inherits the document's
mode and is marked `mode_inherited = TRUE`, because an inherited mode is
weaker evidence than a stated one and resolution should be able to see the
difference. Inheritance never upgrades: a document-level `unknown` cannot
become a chunk-level `explicit_inclusion`.

## Tenant

`tenants` — **this is the agency record.** `name`, `country`, `status`,
`kms_key_id`, `settings JSONB`, `onboarded_at`.
`tenant_users`, `tenant_jurisdictions` (where they are licensed),
`tenant_carrier_appointments` (`carrier_id`, `jurisdiction_code`,
`appointment_type` — direct/wholesaler/MGA, `loa_codes TEXT[]`,
`effective_from`, `effective_to`).
Licence ≠ appointment ≠ line of authority. Model all three; conflating them
produces answers that are legally wrong.

`tenant_groups`, `tenant_group_members`, `tenant_group_sharing`
(`content_kind`, `enabled BOOLEAN DEFAULT FALSE`). `content_kind` ∈
`{sop_carrier_preference, sop_class_restriction, sop_binding_rule,
sop_submission_workflow, sop_service_standard, sop_compliance_rule}`.
`commission_rule` and `carrier_to_agency` are not in the set. Content rows that
can be shared (`chunk_ledger`, `vector_store`, `sop_rules`) carry a
`content_kind TEXT NULL` column so that RLS using `app.group_scopes` can filter
on it. **Shared content is read-only context and does not carry a rank:** it is
returned as `scope: "group"` below every one of the receiving tenant's own
levels, and is never fed to the authority comparison as `agency_sop`.

`sop_rules` — one row per rule. Defined here and nowhere else.

| Column | Type | Note |
|---|---|---|
| `rule_id` | UUID PK | |
| `tenant_id` | TEXT NOT NULL | FK `tenants` |
| `chunk_id` | UUID NOT NULL | FK `chunk_ledger` — the rule's evidence |
| `sop_kind` | TEXT NOT NULL | one of the seven |
| `directive` | TEXT NOT NULL | `prohibit` / `prefer` / `require` / `warn` |
| `rule_text` | TEXT NOT NULL | the rule as written |
| `reason` | TEXT | shown to the producer; an unexplained override gets ignored |
| `carrier_id` | UUID NULL | |
| `lob_codes` | TEXT[] | |
| `class_codes` | TEXT[] | |
| `jurisdictions` | TEXT[] | |
| `business_unit_id` | UUID NULL | |
| `priority` | INT | tie-break within a kind |
| `requires_disclosure` | BOOLEAN | true for `commission_rule` |
| `effective_from` | DATE NOT NULL | for an undated SOP this is the upload date and `effective_date_is_inferred` is TRUE (flagged, never presented as stated) |
| `effective_date_is_inferred` | BOOLEAN NOT NULL | |
| `effective_to` | DATE NULL | |
| `review_by` | DATE | an override older than 18 months is flagged |
| `superseded_by` | UUID NULL | FK `sop_rules` — SOPs supersede, never edit in place |

`clients`, `submissions`, `submission_profiles` — tier 3 lands here.
`submission_profiles` holds extracted facts: class, jurisdictions, revenue,
payroll, TIV, years in business, loss summary. Never free text from the
document.

## Ontology

`concepts` — `canonical_name`, `kind` (class/peril/coverage/industry/term),
`external_refs JSONB`.
`concept_edges` — `from_id`, `to_id`, `relation` (narrower_than /
synonym_of / related_to / excludes / typically_requires), `confidence`,
`source`, `direction_matters BOOLEAN`.
`excludes` edges are never used for query expansion. Expansion follows
`synonym_of` and `narrower_than` only, 2 hops maximum, confidence ≥ 0.60.

## Ops

`ingestion_runs` (run id, source, scope, tenant, `source_object_key TEXT NOT NULL` —
where the run's document bytes are in the object store, so a halted run says where its
input was; parser and normaliser versions, outcome, `halt_reason`, `proposed_diff` JSONB;
`outcome = 'error'` records a refused or failed run with a reason code in `halt_reason`;
`reviewed_by`, `reviewed_at`, `review_decision` ('approved' | 'rejected', only on a `halted` run, written by
UPDATEd by the service role alone: migration 0026; `mode` 'normal' | 'rebaseline' | 'release' and `release_of`, the halted
run a release run lifts, at most one per halted run: migration 0027; a BEFORE INSERT trigger refuses a
row born reviewed and a release run whose target is not an approved halted run: migration 0028; a failed
release is retried by reviving the same release row, never a second insert); `reader_version` (the page
reader's version, compared like the parser and normaliser versions by a release and a re-baseline) and
`reader_counts` JSONB (pages_unread, rows_verified, rows_written, rows_no_code), NULL together when the
reader did not run: migration 0044, ADR 0052),
`crawl_attempts` (source, status, etag, bytes, started, finished),
`query_traces`, `llm_spend`, `virtual_keys`,
`captured_interactions` (including `scope`), `feedback_events`, `audit_log`,
`corpus_epochs` (`scope_key` PK, `epoch BIGINT`) — see below,
`business_units` (`tenant_id`, name),
`tenant_users` (`tenant_id`, `user_sub`, role, `business_unit_id`) and
`tenant_jurisdictions` (`tenant_id`, `jurisdiction_code`, `licence_type`,
`loa_codes TEXT[]`, `surplus_lines BOOLEAN`, `effective_from`, `effective_to`)
are each defined **once**, in the Tenant section above; this section only names
them. Date columns are `effective_from` / `effective_to` throughout, never
`expires_on`.
`underwriting_predicates` (`appetite_row_id`, kind, operator, value, units,
`source_chunk_id`, confidence) — because `appetite_rows` carries revenue and
TIV bands only, and `extract_predicates` had no destination.

PLAN's `crawl_runs` and `doc_versions` are the old names for `ingestion_runs`
and `documents`. Invariant 11's `doc_version_id` means
`chunk_ledger.last_seen_document_id`.

`tenant_group_sharing.content_kind` is an enum, and
**`commission_rule` and `carrier_to_agency` are not in it.** Sharing an
agency's commission arrangement or its private carrier terms with a peer is
the leak invariant 10 forbids for GLOBAL, one step narrower. Shared content
also enters resolution at a rank below the receiving tenant's own SOPs; one
agency's commercial decision must not outrank another's.

### `corpus_epochs` is per scope, not global

One global counter bumped inside every ingestion transaction serialises every
worker on one row, lets any tenant's upload invalidate every tenant's cache,
and lets a tenant watch the number to infer other tenants' activity.

One row per scope key: `'GLOBAL:{carrier_id}'` for GLOBAL content of one
carrier, `'GLOBAL:*'` for structural changes (reference data, ontology), and
each `tenant_id`. A tenant write bumps only that tenant's row, never a
carrier row. The cache key uses the epochs of the scopes it actually read, and
a worker bumps an epoch at the end of its commit so concurrent GLOBAL runs for
different carriers do not contend. `/v1/retrieve` returns an opaque
`cache_token` (a hash of those epochs plus the authority-context version),
never a raw epoch.

## Non-negotiable constraints

1. Every table with tenant-scoped data has `tenant_id NOT NULL` and RLS
   enabled with a policy on `current_setting('app.tenant_id')`.

   **No `tenant_id` column anywhere has a DEFAULT.** A default of `'GLOBAL'`
   means an insert that forgets the column writes to the privileged scope
   silently. Every table also carries
   `CHECK (tenant_id = 'GLOBAL' OR tenant_id ~ '^agy_[a-z0-9]+$')` — anchored,
   so an id can never contain `:` or `*` and corrupt the Redis namespace or the
   offboarding glob — and the API rejects a JWT claim equal to `GLOBAL`.

   **Cross-table consistency.** A row that references a chunk, source or
   document carries the referenced row's `tenant_id` and uses a composite FK
   `(id, tenant_id)`. RLS applies per table; without this a tenant-A row citing
   a tenant-B chunk renders B's text through the citation join. Applies to
   `sop_rules.chunk_id`, `appetite_rows.source_chunk_id`,
   `carrier_jurisdiction_status.source_chunk_id`, `chunk_ledger.source_id` and
   `first_document_id` / `last_seen_document_id`.
2. `GLOBAL` is readable by all tenants, writable only by the ingestion role.
3. No `ON DELETE CASCADE` on anything referencing `chunk_ledger`, ever.
   Chunks retire, they do not delete — with exactly one exception, below.

   **Tenant offboarding is the exception.** It is a deliberate, audited erase
   of one tenant's own content: ledger rows, vector rows, cache entries,
   captured interactions, submissions and virtual keys, with the KMS key
   revoked. It runs as an explicit procedure that writes an audit receipt per
   store, never as a cascade. GLOBAL content is never touched by it. If
   offboarding were a cascade, a mistaken tenant delete would be
   unrecoverable and silent; as a procedure it is neither.
4. Unique on `(source_id, slot_key)` where `state = 'live'` (see above).
5. Per-scope vector indexes are **a performance measure, not an isolation
   layer** — RLS is the boundary. Whether per-tenant partial HNSW indexes are
   used at all is decided by the Phase A benchmark (`12-infrastructure.md`),
   because a bound parameter or an RLS qual may prevent the planner from
   choosing a partial index. Array predicates (`jurisdictions`, `class_codes`)
   cannot be index conditions and are applied during an iterative scan.
