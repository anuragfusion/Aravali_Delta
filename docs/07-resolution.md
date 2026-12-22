# Resolution

Resolution is pure: no IO, no model call. That is what makes it testable, and
it must stay that way. Pure does not mean vague about its inputs.

## Input contract

Resolution takes a typed bundle, assembled by the caller before it runs:

| Input | Source | Never from |
|---|---|---|
| `evidence` | Retrieval — the top k chunks | — |
| `sop_rules` | **Exact SQL** on `sop_rules` for this tenant and scope | retrieval |
| `appetite_rows` | **Exact SQL** on the structured grid | retrieval |
| `status_rows` | **Exact SQL** on `carrier_jurisdiction_status` | retrieval |
| `appointments` | **Exact SQL** on the tenant's appointments | retrieval |
| `tenant_context` | The validated JWT claim | a request body |

**Hard rules never come from retrieval.** If a `class_restriction` or a
`compliance_rule` applies only when its chunk happens to rank in the top 8, a
prohibition is silently dropped on a bad embedding day — and the system
recommends a carrier the agency has banned, with no trace of why. Rules are
fetched by exact query on the filters, every time, whatever retrieval
returned.

**Gaps are computed against the structured tables, not against an empty
result set.** "Nothing was retrieved" and "nothing is established" are
different facts. Filtered ANN search can miss a chunk that exists; treating
that miss as a gap makes the false-gap rate equal to the recall miss rate,
and the user is told "no appetite established in Wyoming" with total
confidence.

**A gap needs two exact checks, neither of them ANN** (ADR 0010 G2): no
applicable `appetite_rows` / `carrier_jurisdiction_status` row for the subject
key, **and** no live chunk found by an exact SQL match on `vector_store`
metadata whose scope covers that key. Structured extraction covers table rows
only (PLAN D2), so prose-only appetite would otherwise read as a gap. When the
only candidates are chunks whose scope is blocked or unknown (mode
`varies_unspecified`/`unknown`, or `all_except` awaiting a verified reference
value), the output is **`scope_unresolved`**, a different code from
`no_appetite_established`.

**A guide that names no states still says what it writes** (ADR 0033, owner ruling 2026-12-07). A row
with a value for this carrier, line and class but no jurisdiction (mode `unknown` or `varies_unspecified`)
is used only when NO state-confirmed statement speaks for the subject. The verdict carries
`jurisdiction_status: not_established` (a confirmed one carries `confirmed`), the matrix label gets the
suffix `_unconfirmed` (`writes_unconfirmed`), and the state is listed under `unconfirmed`, never in the
intersection or in `writes_in`. It is not a gap: the guide did answer, minus the states. Any confirmed
statement for the subject (even a less restrictive one, even a decline) wins outright; a confirmed
statement for ANOTHER state does not confirm this one. An "all states except ..." row is not covered by
this rule (it names an exclusion; `carve_outs` owns it). Invariant 2 holds: an unknown jurisdiction never
satisfies a state filter and never enters the chunk list; its text appears only as the cited source of the
`_unconfirmed` verdict, in `resolution.citations`, and, when the caller asks, in the separate labelled list
`unconfirmed_chunks` (ADR 0059).

**A guide covering part of a state is never confirmed for it** (ADR 0043). A statement carrying a
`partial_jurisdiction` condition ("New York City") is left out of the confirmed pass and joins the
unconfirmed one, beside the guides naming no states: same `_unconfirmed` label, same `unconfirmed`
listing, `jurisdiction_reason: partial_jurisdiction` instead of `guide_names_no_states`. Any whole-state
statement wins outright. Two partial statements that disagree are decided like any other pair (today:
restrictiveness). That is wrong for two parts of one state and is a tripwire, not a rule
(docs/verify.md, "A GUIDE COVERING PART OF A STATE").

**Conditions are shown, never applied** (ADR 0043). `conditions` on the fact verdict is the union of
the winner's and the agreeing statements' conditions (a footnote or footer as `note`, a `restriction`
printed in a class label, a `partial_jurisdiction`), each naming the statements carrying it. Conditions
are not part of the agreement key: two statements that differ only by a condition agree.

The caller assembles the bundle with **exact-key** queries (carrier, jurisdiction,
LOB, class, tenant, as-of date). Applicability matching — class hierarchy,
jurisdiction coverage, which statements share a subject key — is pure code in
`core/resolution/`, not SQL.

`/v1/carriers/{id}/appetite` runs through this same resolver. A second path
that skips authority and eligibility is a second set of answers.

## Precedence: two axes, resolved separately

**Fact axis** — will the carrier write it. Inputs: `appetite_rows`,
`carrier_jurisdiction_status`, and fact chunks. Only levels 2 and 3 take part;
`agency_sop` cannot appear here (CHECK in `02-schema.md`).
1. Carrier-to-agency (rank 50) beats carrier published (rank 10).
2. Carrier published (rank 10) is the baseline.

**Recommendation axis** — should we submit it. Inputs: the fact verdict plus
`sop_rules`. An agency SOP (rank 100) overrides the recommendation, never the
fact. SOP rule kinds follow the table in `00-domain.md`; `compliance_rule`
notices are always `must_display`.

Both axes are returned for every (carrier, jurisdiction): the carrier would
write it, and the SOP says do not submit. Both the winner and the loser are
returned, each with its axis and reason. Hiding the carrier's published
position when an SOP overrides it is how a producer ends up unable to explain
their own recommendation to an underwriter.

### Subject key

Two statements conflict only if they share a **subject key**: (carrier entity
or program, jurisdiction, LOB, class) after applicability matching. A national
statement and a state exception do not "conflict" in the sense of competing;
the more specific one scopes the national one. Different subject keys never
contend. This definition is a domain assumption and is in `docs/verify.md`.

## The ordered list

This is the only precedence list in the specification. `PLAN.md` defers to it.

Within an authority level, compare in this order and stop at the first
difference:

1. **Recency.** More recent `effective_date` wins, at day precision. A date
   stated only as a month or year is compared at that coarser precision and
   counts as equal to any date inside it.
2. **Specificity**, when dates are equal. One fixed order, compared left to right:
   jurisdiction-specific beats national; then class beats LOB-level; then LOB-given beats
   LOB-less; then program beats entity. It lives in one named constant
   (`SPECIFICITY_ORDER` in `core/resolution/jurisdiction.py`). A program says which
   product, not how exact the answer is, so it is last. (Appetite attaches to entity or program,
   never group.) A tie here is never left for later: statements that differ in scope always have an
   order.

   **Until `verify.md` settles the recency-vs-specificity question, if step 1
   and step 2 would pick different winners, return both as `unresolved` and do
   not break the tie.**
3. **Restrictiveness**, when dates and specificity are equal. The more
   restrictive statement wins. The order, least to most restrictive, is
   `target < acceptable < restricted < declined` for appetite and
   `active < restricted < withdrawn` for status; `unknown` and `not_filed` have
   no position and never win this step. A `conditionality`-hedged statement
   ("may", "subject to") is less restrictive than the same unhedged statement.
4. **Confidence**, when all three are equal — and only between statements whose
   confidence came from the same `method`. Confidence across methods is not
   comparable (an LLM's self-reported number is not calibrated); in that case
   go to step 5.
5. Otherwise return both and mark it unresolved. Do not break the tie.
   **Except when they agree (ADR 0039):** statements left after steps 1–4 that say the same thing
   (same axis, value, hedge, exclusions and program) are ONE answer, not a tie: the verdict is that
   value, every one of them is in `basis` and cited. `unresolved` means the statements say different
   things, never that there are several of them. The same fact in two documents is normal.

**Recency comes first, and restrictiveness last, deliberately.** Put
restrictiveness above recency and a carrier can never loosen its appetite in
our system: the 2025 "restricted" outranks the 2026 "target" for ever, and the
producer is told no on a risk the carrier now wants. The failure is invisible,
because a false no is never reported by anyone.

A missing `effective_date` is not recent. It loses step 1 to any dated
statement. An inferred date loses to a stated one **only when the two dates are
equal**; otherwise the dates are compared as given.

### Across levels

On the fact axis, authority level is compared before any of the above, and
recency does not cross it: a 2023 carrier-to-agency email still beats a 2026
published guide on the underwriting fact, because the carrier said it to *this* agency and the
guide is addressed to nobody. This is a domain assumption, not a derivation —
it is in `docs/verify.md` and should be checked with a carrier relations
manager before Phase F.

## `not_applicable` and exclusions

`not_applicable` is off the restrictiveness scale. It takes part in step 1 (recency), step 2
(specificity) and step 4 (confidence); **step 3 cannot compare it**, so when step 3 is all that is left
the result is `unresolved` with both returned and the flag `applicability_conflict`. Between levels,
authority still applies (a level-2 statement beats a published `not_applicable` for this agency). It
is terminal only when it stands alone: a lone `not_applicable` is the verdict. It is never rendered as
`unknown` or a gap: the carrier said something. Whenever one level holds both a `not_applicable` and an
appetite for the same subject key, `applicability_conflict` is raised even if recency decided: it is
a data-quality signal. (ADR 0029, owner ruling 2026-12-07.)

An explicit ineligible list is `declined`. A restriction written inside a label ("except Pipeline
Operations") narrows what that row covers and says nothing about the excluded part, which stays
`unknown` unless another row speaks. (ADR 0029.)

## State carve-outs

"All states except TX" is a statement about TX (ADR 0029 item 18). When the asked state is in a
statement's exclusions the verdict is `not_written`, citing the row, whether or not the included states
were ever filled in (`blocked_on_reference`). The carve-out is scoped national, so a row that names the
asked state itself outranks it. It exists only for a positive appetite (`target`, `acceptable`,
`restricted`): a decline with an exception ("declined everywhere but TX") puts the exception outside the
decline and says nothing about it, and calling it `not_written` would be a false no. The per-state rows
of one expression are one carve-out, never a tie. A carve-out is an answer, never a gap.

The decline's exception is still shown: `FactVerdict.context` carries the expression ("declines this class
everywhere except TX") with no verdict, so the producer can ask the carrier. We do not infer; we do not hide
evidence (owner ruling 2026-12-07).

## Gaps

A gap is a first-class output. "No appetite established for US-WY" is the
correct answer when nothing says otherwise. Never infer from a neighbouring
state, never infer from the carrier's national posture, never infer from a
sibling program.

**A carrier with any matching evidence cannot disappear from the response, even when no verdict can be
made** (owner ruling 2026-12-07). Evidence is a live row, or a live chunk of that carrier that reaches the
state and covers or may cover the line. With a line named, such a carrier is a per-state result; with no
line and no row, it is a `scope_unresolved` gap that cites the covering chunk(s) in `evidence`. Absence
("no appetite established": no row and no covering chunk) and "nothing established" (evidence exists,
no verdict) are different outputs, and when evidence exists absence is not possible.

## Placement and underwriting fit

Two separate outputs (ADR 0029), never one enum.

**Placement**: before recommending, check the tenant's licence (`tenant_jurisdictions`), the
appointment (`tenant_carrier_appointments`) and the line of authority, per jurisdiction and line.
A perfect appetite match with no appointment is a warning, not a recommendation.

**Underwriting fit**: the submission profile against the carrier's bands and predicates (revenue,
TIV, payroll, loss history). `not_evaluable` whenever the profile or the bands are missing.

## Empty inputs give empty outputs

Until `carrier_jurisdiction_status`, `underwriting_predicates` and the class hierarchy have
producers, most results are `not_evaluable`, `not_established` or `unresolved`. That is correct, not a
failure. Nobody fills a missing input to make the answer look complete.

## Assembling the bundle

`core/assemble.py` builds the input bundle with exact-key, batched queries and hands it to
`core/resolution/`. It is neither a route (20-line rule) nor resolution (no IO).
Applicability uses the subject key (carrier, program, jurisdiction, LOB, normalised class label)
until an ontology gives a class hierarchy.

## Multi-state agencies

An agency licensed in several states asks questions that span them. The
behaviour:

- A request with empty `filters.jurisdictions` uses the tenant's licensed set,
  and says so (`jurisdiction_basis`). Aravali does not infer states from text.
  No state asked, and no licensed jurisdiction in the searched scope →
  `no_licensed_jurisdictions`: not a carrier gap, a configuration fact. Never
  an empty answer: an empty answer reads as "nothing found".
- A question naming several states returns a per-state answer, never a
  merged one. "Carrier A writes this in 3 of your 5 states" with the three
  named.
- Where two states disagree, that disagreement is the answer. Collapsing it
  to the majority position is the failure mode to avoid.

## Carrier expansion

When a carrier enters a new state, the old rows are not wrong — they were
right for their period. Insert a new `carrier_jurisdiction_status` row with
its own `effective_from`; close the old one with `effective_to`. Queries are
always as-of. An answer given in March must remain explainable in June.
