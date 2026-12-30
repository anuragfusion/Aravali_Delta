# Isolation

Four layers. A single layer is one bug away from a cross-tenant disclosure,
which in this domain is a reportable incident, not a defect.

| Layer | Mechanism | What it really is |
|---|---|---|
| 1 | `tenant_id` from the validated JWT claim. Never from a body or a header | Trusts whoever mints the claim. FBSPL AI is the only caller and mints tenant claims, so this layer is only as strong as FBSPL AI |
| 2 | Postgres RLS on `current_setting('app.tenant_id')`, plus the DB roles | **The enforced boundary.** Tests concentrate here |
| 3 | Per-scope indexes | A performance measure, not isolation (`02-schema.md` #5) |
| 4 | Per-tenant KMS keys | Covers object storage only; chunk and SOP text sit in Postgres |

The JWT contract (issuer, JWKS, audience, `sub`/`role`/business-unit claims,
service versus user tokens, revocation) is defined in Phase A, before any route
is written.

## Two queues, two roles

One worker process holding both tenant and GLOBAL privileges is a single bug
away from a tenant upload writing shared knowledge.

| Queue | DB role | Writes |
|---|---|---|
| `tenant-ingest` | `aravali_tenant` | tenant scopes only. **No GLOBAL grant** |
| `global-ingest` | `aravali_global` | GLOBAL only |

The job payload carries a **run id and nothing else**. The worker reads the
tenant and the scope from `ingestion_runs` in Postgres. Payloads live in
Redis, and tenant context does not belong in Redis — a payload field that
decides privilege is a privilege decision made in a cache.

"Fails closed" means: a `tenant-ingest` job with no tenant on its run row
raises. A `global-ingest` job has no tenant by design and is not an error —
the two queues are what make that distinction expressible at all.

## The connection-pool case

This is the one that gets shipped. A pooled connection carries
`app.tenant_id` from whoever used it last. If the next checkout does not set
it, RLS silently evaluates against the previous tenant.

The rule: `app.tenant_id` is set with `SET LOCAL` inside the transaction, so
it cannot outlive it. A connection returned to the pool with a session-level
setting still on it is a bug, and the test below must catch it.

## Phase ownership

Isolation is built up across phases, not all at once. This table is canonical;
`CLAUDE.md` and `PLAN.md` defer to it.

| Phase | Owns |
|---|---|
| A | RLS policies with `FORCE ROW LEVEL SECURITY`, separate migration and app roles, `SET LOCAL` discipline, the two-queue role split, and the harness |
| B | Tenant-aware ledger writes — every insert and retire carries a scope |
| E | Retrieval scope isolation — partial indexes, the cache key, parallel scopes |
| G | Endpoint-level and end-to-end tests across every route, plus offboarding |
| G2 | `test_no_agency_path_can_trigger_a_global_run`, `test_tenant_cannot_read_other_tenant_via_documents_and_changes`, `test_a_tenant_named_in_query_or_header_is_a_403_on_every_agency_read`, `test_no_agency_or_reviewer_token_can_reach_jobs_or_the_admin_routes`, `test_every_route_under_admin_and_jobs_depends_on_get_service`, `test_a_quarantined_or_unconfirmed_row_never_appears`, `test_a_run_whose_bytes_are_gone_is_410_with_no_fetch_and_no_write`, `test_an_agency_token_can_never_release_a_run` |
| G2 | `test_the_ops_view_carries_no_text_and_no_tenant_document_name`, `test_the_ops_view_is_service_only` (cross-tenant ops view, metadata only) |
| G2 | `test_a_release_run_whose_diff_differs_from_the_approved_one_stores_nothing`, `test_a_release_run_whose_parser_version_differs_stores_nothing`, `test_release_skips_only_the_thirty_percent_halt`, `test_a_stub_halted_run_is_not_decidable_and_reject_never_unhalts_the_source`, `test_a_failed_release_run_can_be_decided_again`, `test_a_run_is_never_inserted_already_reviewed`, `test_a_release_run_can_only_point_at_an_approved_halted_run`, `test_the_inserting_role_can_see_the_target_run`, `test_the_service_tenant_filter_is_a_path_segment_and_no_agency_route_accepts_one` (ADR 0037: one test per guard) |

A test lands in the phase that first makes it meaningful, and is never
deleted afterwards. Writing all eleven in Phase A means nine of them assert
against code that does not exist.

## The suite — never deleted once written

**This is the single list of never-delete tests.** `CLAUDE.md` §6 refers here.
A test lands in the phase that first makes it meaningful (ADR 0010 C9).

| Phase | Test |
|---|---|
| A | `test_pooled_connection_does_not_inherit_the_previous_tenant` |
| A | `test_agency_roles_cannot_insert_into_global`, `test_updating_global_rows_affects_nothing` |
| A | `test_tenant_sees_own_and_global_but_never_another_tenant` |
| A | `test_each_tenant_is_blind_to_the_other` (at the DB, as the app role) |
| A | `test_a_row_cannot_reference_another_tenants_row` (composite FK, S1) |
| A | `test_tenant_id_shape_is_enforced_in_the_database` |
| A | `test_another_tenants_model_id_is_a_404_and_changes_nothing` (ADR 0011) |
| A | `test_the_resolver_cannot_be_pointed_at_another_tenant` (ADR 0011) |
| A | `test_a_lookup_failure_fails_closed_instead_of_using_our_model` (ADR 0011) |
| A | `test_a_tenant_in_the_json_body_is_403` (invariant 18; the token's tenant wins and a body tenant is a 403, never a merge) |
| B | `test_a_function_called_without_a_tenant_context_fails_closed`, `test_a_job_on_the_wrong_queue_fails_closed` |
| B | `test_a_single_crawl_never_retires_and_two_independent_crawls_do` |
| B | `test_a_mass_change_halts_and_stores_nothing` |
| B | `test_a_quarantined_replacement_never_retires_its_predecessor` |
| B | `test_ingest_roles_cannot_overwrite_a_chunk_in_place` (invariant 5, column grants) |
| B | `test_a_tenant_ingest_cannot_write_a_global_chunk` (invariant 1) |
| B | `test_a_live_level2_fact_cannot_rest_on_an_unconfirmed_chunk` (invariant 19, ADR 0012) |
| B | `test_a_chunk_cannot_be_unconfirmed_while_a_live_fact_relies_on_it` (ADR 0012) |
| B | `test_ingest_roles_cannot_confirm_anything` (ADR 0012) |
| B | `test_no_role_but_the_service_can_update_any_column_of_an_authority_table`, `test_a_confirmed_live_row_cannot_be_edited_by_the_ingest_role` (invariants 5 and 19, migration 0025) |
| B | `test_the_ingest_role_cannot_insert_a_live_row_on_an_unconfirmed_chunk` (invariant 19, migration 0015) |
| B | `test_a_quarantined_chunk_cannot_be_indexed_however_the_row_is_labelled` (migration 0016) |
| B | `test_a_chunk_cannot_leave_live_while_it_is_indexed` (migration 0016) |
| B | `test_the_request_path_never_sees_a_quarantined_fact` (ADR 0013) |
| B | `test_curated_without_a_reviewer_is_refused` (invariant 8) |
| B | `test_the_ontology_writer_can_neither_insert_nor_set_review_columns` (invariant 8) |
| B | `test_a_body_too_large_to_scan_is_refused_not_skipped` (invariant 18) |
| B | `test_every_input_changes_the_key` (invariant 14: state, carrier, line, include_global, submission, groups, SOP edit and both epochs each change the key) |
| B | `test_another_tenants_chunk_is_not_found_and_nothing_changes` (ADR 0014) |
| B | `test_the_request_role_still_cannot_set_confirmation_directly` (ADR 0014) |
| B | `test_ingest_roles_cannot_call_the_chunk_review_functions` (ADR 0014) |
| B | `test_no_application_role_can_call_the_edge_review_functions` (invariant 8) |
| B | `test_only_a_named_reviewer_may_review` (ADR 0014) |
| D | `test_unknown_jurisdiction_never_stores_a_non_empty_array`, `test_nothing_stated_is_unknown_with_an_empty_array` |
| D | `test_a_chunk_with_no_citation_page_is_quarantined_not_written_with_a_null` (invariant 6) |
| D | `test_null_reference_value_is_not_false` |
| E | `test_different_tenants_never_share_a_key` (invariant 14) |
| G | `test_a_platform_role_may_not_carry_a_tenant_claim_at_all_even_an_empty_one`, `test_an_agency_token_can_never_reach_a_platform_route` (ADR 0031) |
| G | `test_tenant_cannot_read_other_tenant_via_every_endpoint` (`/v1/retrieve` and the appetite read; G2 endpoints add to it) |
| G | `test_tier3_content_never_enters_vector_store` (`tests/isolation/test_tier3.py`: structural today, no submission producer exists; extend when one does) |
| G | `test_tenant_deletion_removes_vectors_and_ledger_rows` (`tests/isolation/test_offboarding.py`: counts every tenant table before and after; another agency and GLOBAL unchanged) |
| H | `test_level2_never_auto_promotes_to_global`, `test_level2_unconfirmed_is_quarantined` (`tests/isolation/test_level2_ingest.py`; written 2026-12-09 when the gate found the level-2 code live) |
| C3 | `test_a_legend_level_without_a_named_confirmer_is_refused`, `test_a_level_with_a_blank_confirmer_is_refused_by_the_check`, `test_a_legend_level_outside_the_six_is_refused`, `test_a_confirmed_entry_cannot_be_confirmed_again`, `test_an_unconfirmed_entry_reads_as_level_none_never_as_a_level` (`tests/integration/test_legend_entries.py`; ADR 0050: a level is NULL until a named human confirms it, once) |
| C3 | `test_no_ingest_role_can_set_a_legend_level`, `test_an_agency_cannot_write_a_legend_entry`, `test_an_agency_can_read_a_global_legend_entry` (`tests/isolation/test_legend_confirmation.py`; invariant 1, ADR 0050) |
| C3 | `test_a_lob_entry_is_stored_without_a_code`, `test_a_lob_entry_can_never_carry_a_level`, `test_a_legend_entry_can_never_carry_a_code`, `test_a_lob_code_is_set_once_by_the_definer_function`, `test_confirm_lob_entry_refuses_an_unknown_entry_and_a_blank_reviewer`, `test_confirm_lob_entry_refuses_a_legend_entry_as_wrong_kind`, `test_confirm_legend_entry_refuses_a_lob_entry_as_wrong_kind`, `test_a_code_not_in_lines_of_business_is_refused_by_the_database`, `test_confirmed_by_and_confirmed_at_stay_together_with_a_code`, `test_the_definer_functions_search_path_puts_pg_catalog_first`, `test_the_owner_role_can_still_edit_an_unconfirmed_row_but_never_a_confirmed_one` (`tests/integration/test_legend_lob.py`; ADR 0050 addendum: a line-of-business code is NULL until a named human confirms it, once; the FK is the only list) |
| C3 | `test_an_agency_role_cannot_write_a_code` (`tests/isolation/test_lob_confirmation.py`; no ingest, agency or API role can write a lob code or run `confirm_lob_entry`: ADR 0050 addendum) |
| C3 | `test_the_cli_confirms_a_lob_with_a_code_and_a_level_for_a_legend_entry`, `test_the_cli_refuses_an_unknown_code_with_one_line_and_nonzero_exit`, `test_the_allowlist_applies_to_a_lob_confirmation`, `test_the_cli_says_no_such_entry_for_an_unknown_entry`, `test_the_cli_names_the_code_problem_only_for_the_code_fk` (`tests/integration/test_confirm_legend_cli.py`; ADR 0050 addendum) |
| R1 | `test_an_agency_role_cannot_read_reader_replies`, `test_an_agency_role_cannot_write_reader_replies`, `test_a_stored_reader_reply_is_never_overwritten`, `test_no_app_role_can_update_or_delete_a_reader_reply` (`tests/integration/test_reader_replies.py`; ADR 0051: a stored page-reader reply is GLOBAL-only, never overwritten, never updated or deleted) |
| R2 | `test_a_multi_code_confirm_by_a_blank_reviewer_is_refused`, `test_an_unknown_code_in_a_multi_code_confirm_is_refused_by_the_fk`, `test_lob_codes_cannot_be_changed_once_confirmed`, `test_a_multi_code_confirm_refuses_no_codes_an_unknown_entry_and_a_legend_entry`, `test_the_multi_code_definer_functions_search_path_puts_pg_catalog_first` (`tests/integration/test_legend_lob_codes.py`; migration 0043, owner ruling 2026-12-13: several codes for one printed line, each an FK, set once by a named human through `confirm_lob_entry_codes`) |
| R2 | `test_no_ingest_or_agency_role_can_set_lob_codes` (`tests/isolation/test_lob_codes_confirmation.py`; no ingest, agency or API role can write `legend_entry_codes` or run `confirm_lob_entry_codes`) |
| R2 | `test_a_rebaseline_when_only_the_reader_version_changed_is_not_refused`, `test_a_rebaseline_under_the_same_parser_normaliser_and_reader_version_is_refused` (`tests/integration/test_rebaseline.py`), `test_a_release_run_whose_reader_version_differs_stores_nothing` (`tests/integration/test_release_guards.py`), `test_a_re_enrich_release_under_another_reader_version_is_drift` (`tests/integration/test_re_enrich.py`) (invariant 3, ADR 0052: the reader version is compared like the parser and normaliser versions) |
| R2 | `test_the_gate_is_closed_when_the_setting_is_off`, `test_the_gate_is_closed_when_any_chunk_already_has_appetite`, `test_the_gate_is_closed_for_a_tenant_document`, `test_without_a_confirmed_code_a_verified_row_is_counted_and_never_written` (`tests/unit/test_reader_ingest.py`), `test_replies_are_stored_even_when_the_run_halts`, `test_a_document_the_pattern_path_reads_is_identical_with_the_reader_on_and_off` (`tests/integration/test_reader_ingest.py`) (ADR 0052: the reader runs on silent GLOBAL documents only, writes a row only under a human-confirmed code, and stores its replies before the apply transaction) |
| R4 | `test_confirm_group_without_a_carrier_is_refused`, `test_confirm_group_across_carriers_needs_all_carriers`, `test_confirm_group_never_changes_a_confirmed_entry`, `test_confirm_group_by_a_reviewer_outside_the_allowlist_is_refused` (`tests/integration/test_confirm_group_cli.py`; ADR 0054: a group is confirmed entry by entry through the definer functions by an allowlisted human, for one carrier unless the person states `--all-carriers`, and never touches a confirmed entry) |
| R4 | `test_the_reader_path_never_reads_the_level_words_csv_or_wording_levels`, `test_a_reader_level_comes_only_from_this_documents_confirmed_entry`, `test_after_a_level_confirmation_re_enrich_changes_rows_not_chunks_with_no_model_call` (`tests/integration/test_reader_levels.py`; ADR 0054: a reader level comes only from this document's human-confirmed legend or heading entry, never the CSV, `wording.LEVELS` or another document; a confirmation changes rows, never chunk content, with no model call) |
| R5 | `test_a_discard_moves_the_whole_reply_and_a_second_discard_moves_nothing`, `test_a_discard_without_a_named_person_is_refused_by_the_check`, `test_a_discard_without_a_reason_is_refused_by_the_check`, `test_no_role_can_delete_a_reader_reply_directly`, `test_only_the_service_role_can_discard_a_reader_reply`, `test_a_discard_record_is_written_only_by_the_function_and_never_changed`, `test_an_agency_role_cannot_read_the_discards`, `test_the_discard_functions_search_path_puts_pg_catalog_first` (`tests/integration/test_reader_reply_discards.py`), `test_reread_without_a_named_person_and_a_reason_exits_nonzero_with_no_db_call` (`tests/unit/test_reread_pages_cli.py`) (migration 0045, ADR 0051 addendum: a stored reader reply leaves the cache only through `discard_reader_reply`, run by the service role for a named person with a reason, and is kept whole in `reader_reply_discards`; no role deletes it directly) |
| G | `test_no_agencys_private_text_is_ever_in_the_unconfirmed_list` (`tests/isolation/test_unconfirmed_chunks.py`), `test_an_unconfirmed_chunk_is_never_in_chunks`, `test_text_that_names_any_state_is_never_labelled_as_naming_none`, `test_a_guide_titled_for_a_state_is_not_a_guide_that_names_none`, `test_a_territory_or_a_province_gets_nothing_from_a_us_guide`, `test_the_flag_changes_no_chunk_no_verdict_and_no_gap` (`tests/integration/test_unconfirmed_chunks.py`; invariant 2, ADR 0059) |

### Planned: not yet written

These names are promises, not tests. Each is due when the CODE it guards exists, not when a
hand-written line says a phase is done: the third cell is `glob` :: `regex`, and
`ops/checks/never_deleted.py` fails `make lint` for a due test that does not exist. A planned test
that now exists must move up into the table above. A row with no such cell fails too.

| Phase | Test | Due when |
|---|---|---|
| D2 | `test_withdrawal_indexes_immediately` | `core/**/*.py` :: `INSERT INTO carrier_jurisdiction_status` |
| D/E | `test_exclusion_not_satisfied_by_expanded_concept` (ontology owner phase; invariant 9) | `core/ontology/[!_]*.py` :: `.` |
| E | `test_tenant_group_sharing_denied_when_not_enabled` (invariant 15; moved from H) | `core/**/*.py` :: `[A-Z]+\s+tenant_group_sharing` |
| E | `test_tenant_group_sharing_scoped_to_enabled_content_kinds` (invariant 15; moved from H) | `core/**/*.py` :: `[A-Z]+\s+tenant_group_sharing` |
| H | `test_tenant_data_never_trains_a_shared_model` | `core/capture/[!_]*.py` :: `.` |

Invariants 9 and 15 have no code today (`core/ontology/` is empty; nothing fills `group_scopes`,
`docs/verify.md`). Their tests become due the moment a module appears there.

"Fails closed" is the standard throughout: a missing tenant context raises,
it never defaults to GLOBAL and never defaults to no filter.

## RLS specifics the policies must get right

- **`FORCE ROW LEVEL SECURITY`** on every tenant table. A table owner bypasses
  RLS without it, and migrations run as an owner.
- Migrations and the application use **different roles**. The isolation suite
  runs as the app role, or it proves nothing.
- `current_setting('app.tenant_id')` raises when unset; the two-argument form
  returns NULL and is **fail-open** if the policy then compares loosely. The
  policy must fail closed on both NULL and empty string.
- The write `WITH CHECK` excludes `'GLOBAL'` for the app role. Read may
  include it; write never.
- `GLOBAL` is not a tenant, so either a reserved `tenants` row exists — and is
  then explicitly excluded from the offboarding procedure — or the FK is
  dropped. Decide; do not leave it to a migration author.
- The two parallel scope queries each need their own transaction and their own
  `SET LOCAL`. Thread pools and contextvars are the known way to lose this.
- **Group sharing needs a second setting.** One `app.tenant_id` cannot express
  "this tenant plus the enabled content of its groups". Set
  `app.group_scopes` alongside it, resolved server-side from
  `tenant_group_sharing` at request start — never from anything the caller
  sends. Enforcing sharing outside RLS would mean layer 2 does not cover it,
  and layer 2 is the layer that holds when the others have a bug.
- **Ops tables get their own policies.** "GLOBAL is readable by all" is a rule
  for *content*. Applied to `sources_registry` it exposes auth-walled portal
  URLs; applied to `ingestion_runs` it exposes halted diffs and crawl health
  to every tenant. Ops tables are readable by their owning tenant and by the
  service role, and GLOBAL ops rows by the service role alone.
- **`GLOBAL` as a FK target — decided:** a reserved `tenants` row with
  `tenant_id = 'GLOBAL'` exists so the FKs hold, and the offboarding procedure
  carries an explicit guard refusing to run against it. A test asserts the
  refusal. The alternative — dropping the FKs — loses referential integrity on
  every tenant table to solve one row.
- **Level-2 is quarantined until a human confirms it** (ADR 0010 D2). No chunk
  carries rank 50 while unconfirmed.
- **Promotion counts** (PLAN H) are computed by a service role and shown only to
  FBSPL reviewers, never to an agency user: even a bare number discloses that
  other tenants hold the content.
- A `global-ingest` job whose run row carries a tenant **fails**, in the same
  way a `tenant-ingest` job with no tenant fails. The check runs in both
  directions or it only catches the mistake nobody makes.

## Deletion

Tenant offboarding erases, in this order, with a per-store receipt:

`feedback_events` → `captured_interactions` → `query_traces` → `llm_spend`
→ cache keys (`arv:{env}:*:{tenant_id}:*`) → `submission_profiles` →
`submissions` → `clients` → `sop_rules` → `underwriting_predicates` →
`appetite_rows` → `carrier_jurisdiction_status` → `vector_store` →
`chunk_ledger` → `documents` → `ingestion_runs` → `crawl_attempts` →
`sources_registry` → `tenant_carrier_appointments` → `tenant_jurisdictions` →
`tenant_users` → `business_units` → `tenant_group_sharing` →
`tenant_group_members` → `corpus_epochs` (the tenant's row) → `virtual_keys` →
`tenant_models` → `page_readings` (GLOBAL only by CHECK, ADR 0076: it never holds a tenant's row; it is
listed so the erase list covers every table with a `tenant_id`) → object storage → KMS → `tenants` (ADR 0034: the row goes last and carries the marker
`offboarding` until then, so a failed run can be resumed). LiteLLM's own spend schema is not erased here:
it is kept for billing and purged on a schedule (ADR 0034). A tenant with that marker is refused with 403.
An id with a `tenant.offboarded` receipt is never onboarded again.

Receipts are written to `audit_log` with the tenant id **as text, with no FK to
`tenants`**, so they outlive the tenant row. `audit_log` is the one table
offboarding does not erase.

Order is load-bearing because the FKs do not cascade, by design. GLOBAL rows
are never touched. The KMS key is revoked last.

Two things the KMS key does not cover: chunk text and SOP text sit in
Postgres, not object storage, so revoking the key does not erase them — the
rows must actually be deleted. And backups and WAL retain the data for the
retention window; state that window in the tenant agreement rather than
implying immediate erasure. A deletion that leaves
orphan vectors is a deletion that did not happen. Test it by counting rows
before and after, not by calling the delete function and asserting it returned.

## Reviewer roles (ADR 0029)

Two roles, never one. The **agency reviewer** confirms their own tenant's level-2 content and can
affect one tenant. The **FBSPL reviewer** promotes to GLOBAL, settles legend and shape issues and
releases halted runs, and can affect everyone. The second needs its own claim and its own endpoints, and
no agency token reaches them. Today only the agency role exists (ADR 0014); the issuer of both claims is
undecided.

## Known residual risk: `app.tenant_id` is a setting (ADR 0029)

RLS reads `app.tenant_id`, and any SQL running as the app role can change it
(`SELECT set_config('app.tenant_id', ...)` inside a request's transaction reads another tenant's
rows). The database alone cannot stop that. Two things carry the weight instead:

- **The control: no SQL outside `core/db/`.** The import-linter rule keeps `sqlalchemy` out of `api/`
  and `worker/`, and `test_only_core_db_can_run_sql_or_touch_the_tenant_setting` scans every module for
  `.execute(`, `set_config(`, `SET LOCAL/ROLE/SESSION` and the setting names. The attack surface is the
  repositories, which are reviewed; without the rule it is the whole codebase.
- **The pin:** `test_a_raw_set_config_inside_a_session_does_move_the_tenant` (never deleted) states the
  risk as a fact, so nobody mistakes layer 2 for stronger than it is. If the database ever refuses it,
  flip that test and close this section.

Not chosen: `SET ROLE` per tenant. Thousands of tenants means thousands of database roles and it
breaks connection pooling; the cure is worse than the disease.
