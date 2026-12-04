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
    carve-out, "all states except TX", is a different question and stays open.)

## Done and still to do

- Done: `fetch_structured` and `fetch_live_appetite` honour `as_of` (default today; a date nobody
  stated is no limit; both ends of a window are valid).
- `lob_codes` on the chunk in enrichment; the LOB filter in `core/retrieval` after that.
- Refuse a non-empty `class_codes`.
- Resolution: `not_applicable` as a terminal verdict (open: the owner has not ruled on it), and a
  decision whether an exclusion surfaces as "not written" (open).
- Still unanswered from the audit: `app.tenant_id` is a setting any API session can change (the real
  boundary is `tenant_session` alone), and `answer_structured` has no `include_global`.
