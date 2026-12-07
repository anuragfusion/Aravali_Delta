# ADR 0037: Phase G2 — documents, jobs, changes, release of a halted run, GLOBAL ingest trigger

Status: owner-approved 2026-12-07 (release mechanism C; changes derived from the ledger; trigger B;
tenant in the path for service reads; insert guard as a trigger). Tests first, built.

## Decisions

1. **Release (invariant 3).** Approving a halted run enqueues a NEW run, `mode='release'`,
   `release_of=<halted run>`, that re-reads the SAME stored bytes. Reject stores nothing and returns the
   source to `active`. Both write `audit_log` in the decision's transaction.
2. **The release applies only the diff the reviewer saw.** Approve re-derives the diff from the stored
   bytes (bytes gone: 410, never a fresh fetch) and compares counts and parser/normaliser versions with
   `proposed_diff` (409 `drift`). The release run compares AGAIN, in the worker, before applying: a
   parser deploy or a crawl between approval and execution ends it `halted: release_drift`, nothing
   stored. The approve-time check alone was in an earlier draft of this ADR and not in the worker; the
   invariant audit found it. Each guard below now has a test named after it.
3. **A release skips the 30% halt only.** The every-live-chunk-absent halt still fires.
4. **Decidable** = has a `proposed_diff`, source still `halted`, the latest such run for the source, and
   undecided or its release run failed. A stub halted run ("source is halted pending review") is never
   decidable, so rejecting it cannot un-halt the source.
5. **Retry** of a failed release (error, timeout, drift) is approve again, which revives the SAME
   release row by UPDATE. One release row per halted run (0027's unique index) stays true.
6. **Schema guard (0028).** A BEFORE INSERT trigger refuses a row born reviewed and a release row whose
   target is not an approved halted run. Not a CHECK (needs insert vs update, and another row); not a
   grant (a grant says who writes, not what may be written; `aravali_api` needs INSERT for G2d). Not
   SECURITY DEFINER: the lookup runs under the inserting role's RLS; a test proves each role sees its
   own target.
7. **One prepare path.** `core/ingest.derive_chunks` is used by the worker and by the re-derivation, so
   the reviewer's diff and the applied diff come from the same code.
8. **Invariant 18 restated** (CLAUDE.md): a caller never widens its scope. Agency: tenant only from the
   JWT. Service: may narrow to one tenant by path segment only — `/v1/admin/tenants/{tenant_id}/…`.
9. **Changes** are derived from the ledger, no new table; live and confirmed rows only; each carries
   `jurisdiction_mode`. Retention, cursor ordering and authority/placement are open (docs/verify.md).
10. **GLOBAL ingest trigger**: service token only, 202, server-generated object key; a URL registered to
    another carrier is 409 `carrier_mismatch`.

## Tests that hold these (never deleted)

`test_a_release_run_whose_diff_differs_from_the_approved_one_stores_nothing`,
`test_a_release_run_whose_parser_version_differs_stores_nothing`,
`test_release_skips_only_the_thirty_percent_halt`,
`test_a_stub_halted_run_is_not_decidable_and_reject_never_unhalts_the_source`,
`test_a_failed_release_run_can_be_decided_again`, `test_a_run_is_never_inserted_already_reviewed`,
`test_a_release_run_can_only_point_at_an_approved_halted_run`,
`test_the_inserting_role_can_see_the_target_run`,
`test_the_service_tenant_filter_is_a_path_segment_and_no_agency_route_accepts_one`.
