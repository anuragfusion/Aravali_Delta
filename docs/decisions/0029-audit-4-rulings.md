# ADR 0029: rulings from the 2026-12-04 audit (before Phase F)

Status: **accepted by the owner, 2026-12-04.** Docs only; the code changes are listed at the end and
come separately, tests first.

1. **Placement and underwriting fit are two objects** in the API and in resolution (`docs/03`,
   `docs/07`). "Can I place this" (licence, appointment, line of authority) is not "does the risk fit
   their box" (revenue, TIV, loss history). One enum cannot say "appointed but outside the revenue band"
   against "fits but not appointed". Cheap now: FBSPL AI has not built against the contract. PLAN F:
   `placement.py` and `fit.py`.
2. **LOB comes from enrichment, not from D2.** `vector_store` is a projection of `chunk_ledger`; if its
   `lob_codes` were copied from `appetite_rows`, re-running extraction would force an index rebuild and
   the dependency would point the wrong way. Enrichment fills `lob_codes` on the chunk from the headers of
   the columns it covers. **The API takes `class_label`, not `class_codes`**: no guide prints a code and
   no crosswalk is verified, so a code filter would always answer empty, which reads as a gap. A missing
   field is better than a false gap. `class_codes` is reserved and refused (400) when non-empty.
3. **Liveness of an appetite row is the chunk's, by join, not a column.** A duplicated state column
   needs a writer, a writer can fail, and then rows stay `live` after their chunk retired: the ledger
   would no longer be the source of truth. Reads join `chunk_ledger` on `state = 'live'` (an indexed FK
   join). **`as_of` is a different matter**: it is a validity window (`valid_from`, `valid_to`,
   `effective_date`), and the structured reads ignore it today. That is a bug, not a design question.
4. **Two reviewer roles, two claims, two endpoints.** The *agency reviewer* confirms their own tenant's
   level-2 content ("yes, this carrier email reached us"); the effect is one tenant. The *FBSPL reviewer*
   promotes to GLOBAL, settles legend and shape issues and releases halted runs; the effect is everyone.
   Invariant 10 (level 2 never auto-promotes) makes promotion FBSPL's job, and confirming one's own
   tenant's content the agency's. ADR 0014's claim names (`role = reviewer`, `sub`) are the agency role;
   the FBSPL role and its claim are not built and the JWT issuer is still open (`verify.md`).
5. **A `core/assemble.py` module** builds resolution's input bundle (exact-key, batched queries).
   It is not a route and not resolution. The "assemble" stage already has a budget in `docs/06`.
6. **An empty input gives an empty output, and that is correct.** The first resolver will mostly return
   `not_evaluable`, `not_established` or `unresolved` because `carrier_jurisdiction_status`,
   `underwriting_predicates` and the class hierarchy have no producer. Nobody fills them to look complete.
7. **Three unsourced domain rules** go to `verify.md`: specificity order, hedged-is-less-restrictive, and
   the 18-month SOP review.

8. **`app.tenant_id` is a known residual risk**, written in `docs/13` with its test. The control is
   "no SQL outside `core/db/`", scanned by a test, not only by import-linter. `SET ROLE` per tenant is
   refused.
9. **`not_applicable` is terminal within its level only.** It never competes: it is not below `target`
   or above `declined`, it is off the scale, returned as found with its own display. Across levels,
   authority precedence still applies: a published `not_applicable` loses to a carrier-to-agency
   statement addressed to this agency. It is never a gap: the carrier said something, and showing
   `unknown` throws that away.
10. **Two kinds of exclusion, two meanings.** An explicit ineligible list ("Ineligible: unlicensed day
    care centres, drop-off facilities, Head Starts") is `declined`: a statement, shown. A restriction
    inside a label ("Oil and Gas — except Pipeline Operations") narrows the subject of that row and
    says nothing about the excluded part: that part is `unknown` unless another row speaks. (A state
    carve-out is decided in item 18.)

11. **Specificity is one fixed order (2026-12-07).** jurisdiction > class > LOB > program, in a named
    constant. Texas LOB-level beats national class-level for Texas roofing: a state carve-out exists
    for that. Program is last because it scopes the product and does not sharpen the answer. This is a
    domain assumption (verify.md), not a derivation.
12. **`not_applicable` joins steps 1, 2 and 4, not step 3.** Only restrictiveness cannot compare it, so
    if that is all that is left the result is `unresolved`, with both returned. Terminal only when it is
    the lone statement. Same level, appetite and `not_applicable` together: `applicability_conflict`
    flag, always.
13. **Ambiguity shows more, never less.** A false no is never reported by anyone (the producer does not
    submit); a false yes is caught when they call the carrier. Where a rule is ambiguous (band ends are
    inclusive), pick the reading that keeps the carrier visible.
14. **No application role UPDATEs an authority-bearing table (migration 0025).** The review of
    invariant 19 showed 0015 already stops a row going live on an unconfirmed chunk; what stayed open was
    editing a CONFIRMED row's content. `appetite_rows`, `carrier_jurisdiction_status`,
    `underwriting_predicates` and `sop_rules` lose UPDATE for the tenant and global ingest roles. When
    withdrawal or SOP supersession arrives, grant one column (`effective_to`, `valid_to`,
    `superseded_by`), never the table.
15. **Level-2 chunks get reserved slots in retrieval, not unbounded inclusion.** `k * level2_reserve_fraction`
    (0.5, in settings) slots go to the agency's own level-2 chunks, best by score among them; the rest
    go to everything else by score; unused slots go to the remaining level-2. A score cut must not drop
    the carrier's email, and the published baseline must not vanish (the spec returns every applicable
    level with citations).
16. **`placement` keeps three fields in the API (2026-12-07).** Doc 03 had collapsed licence,
    appointment and LOA into flat strings (`ok|no_license|wrong_loa|...`). Flattening is a resolution
    decision, and doing it in `api/` would break the layering. The contract changed before Phase G, while
    nothing depends on it. `not_recorded` (no record) and `not_evaluable` (no profile) are both kept.
17. **A rule that cannot be matched is shown, not dropped.** An SOP naming class codes (or any
    `class_restriction`) is cited with verdict `unresolved`: the agency's own rule must never vanish
    silently, and nothing can match it to a class label yet. Disclosure is never optional:
    `commission_rule` is disclosed even when `requires_disclosure` is false.
18. **A state carve-out is a statement about the excluded state (owner ruling, recorded 2026-12-07).**
    "All states except TX" says something about TX: the asked state is `excluded`, shown as "not
    written", citing the expression. It holds even when `scope_resolution = blocked_on_reference`: the
    included states cannot be counted, but what is excluded BY NAME is certain. Two kinds of exclusion
    stay apart:
    - an explicit ineligible list (Markel: "Ineligible: unlicensed day care centers") is `declined`: a
      real refusal, shown;
    - a restriction inside a label (Chubb: "Oil and Gas - except Pipeline Operations") narrows the
      row's subject and says nothing about the excluded part: nothing is read from that row for
      pipelines.
    Built (2026-12-07): verdict `not_written` in `core/resolution/jurisdiction.py` `carve_outs`, tests in
    `tests/unit/test_resolution_carveout.py`. One reading the ruling did not spell out: a carve-out of a
    DECLINE ("declined in all states except TX") says nothing about TX, because the exception is outside
    the decline; "not written" there would be a false no. **Confirmed by the owner (2026-12-07)**, with one addition: the
    expression is surfaced as `context` on the verdict, with no verdict of its own.
19. **Phase F is code-complete and gate-incomplete.** Engineering and architecture gates pass; the
    domain gate needs the probe harness (E2), which waits on the owner's held-back questions. The
    three-gate rule bends here on purpose and PLAN.md says so. Phase G depends on F's code, which passes
    two gates, not on the probe, which measures retrieval recall and not resolution (resolution is
    verified by unit tests at 100% branch coverage).
20. **Audit findings of 2026-12-07 fixed before Phase G.** `loa` is never `not_held` (one value,
    `not_recorded`, with the reason in `warnings`); a chunk hides a gap only if it is this carrier's,
    fact-level and tagged with this line; `assemble` refuses any engine but the request role (the
    isolation of a `core/` module is not left to its caller); `k` below 1 is refused. Of the 14
    listed-but-missing never-deleted tests, none ever existed in git history under that name: the list
    names planned tests, and nothing enforced it.

## Done and still to do

- Done: `fetch_structured` and `fetch_live_appetite` honour `as_of` (default today; a date nobody
  stated is no limit; both ends of a window are valid).
- `lob_codes` on the chunk in enrichment; the LOB filter in `core/retrieval` after that.
- Refuse a non-empty `class_codes`.
- Resolution F1 and F2 (authority, jurisdiction order, gaps, placement, fit, SOP, multistate, assemble) are built. The carve-out verdict of item 18 is built.
- Still unanswered from the audit: `app.tenant_id` is a setting any API session can change (the real
  boundary is `tenant_session` alone), and `answer_structured` has no `include_global`.
