# ADR 0043: conditions are surfaced, and a guide for part of a state is partial

Status: **accepted by the owner, 2026-12-08** (rulings 1-9 below). Amends ADR 0033 (guides naming no
states) and ADR 0041 (class lists).

## The failure

Three things a document attaches to an answer were stored and never shown: the class list's "Certain
coverages vary by state ..." footer, a footnote (Chubb's star), and a restriction printed in a class
label (CA "Floor Covering Stores (Excl General Liability)"). A hidden condition makes a wrong placement.
And the two Hartford New York guides ("New York City"; "New York State (excludes NYC)") claimed no state,
so a New York question found neither.

## The decision

1. **One field, one `kind`.** `Condition(kind, text)`, kind one of `note` (footnote or footer),
   `restriction` (printed inside a class label), `partial_jurisdiction` (the guide covers part of the
   state). Stored in `appetite_rows.provenance.conditions`; a row written before this has its footnote in
   `provenance.footnote` and is read as a `note`. No migration.
2. **The union is shown.** `fact.conditions` holds the winner's and every agreeing statement's
   conditions, each naming the statements that carry it. A loser's are not shown. Conditions are not
   part of the agreement key: a hidden condition makes a wrong placement, a shown one only a question.
3. **Shown, never applied.** No condition changes a verdict.
4. **A restriction is split from the class.** `class_label` is the core name a producer asks for
   ("Floor Covering Stores"); `provenance.label_raw` keeps the printed label; the chunk text and its
   display path keep what the page prints. Only a trailing "(Excl ...)" is read as a restriction.
   Chunker version c3.
5. **A restriction travels on every line of the page** (BOP, WC, Auto). It is printed on the class, not
   on a line. Whether General Liability touches BOP only is in docs/verify.md.
6. **A part of a state gives the state, as partial.** `SUB_STATE_AREAS` names New York City and NYC as
   parts of New York. The title's own words from the place onward ("New York State (excludes NYC)", "New
   York City") become a `partial_jurisdiction` condition on every row. A part of a state named beside
   another state gives no scope at all.
7. **Partial is never confirmed.** A partial statement is left out of the confirmed pass and joins the
   unconfirmed one (ADR 0033): `writes_unconfirmed`, listed under `unconfirmed`, reason
   `partial_jurisdiction`. A whole-state statement wins outright.
8. **No sub-state model.** Two partial statements that disagree are decided like any other pair (today,
   restrictiveness: a city decline would answer upstate too). No guide does this today; a tripwire test
   names the docs/verify.md row to go to when one does.
9. **Industry is not added to `stable_path`.** A class printed twice is two slots of one hash (docs/02).

## Verification: what was and was not seen end to end

- **Restriction: verified on dev, 2026-12-08.** After the c3 re-baseline, CA "Floor Covering Stores"
  rows for BOP, WC and Auto carry the `restriction` condition and `label_raw`.
- **New York partial: implemented and tested (unit, golden, integration on a fresh ingest), NOT
  verified on dev.** The scope comes from enrichment (the title), not from the chunk text, so the
  chunk hash is unchanged and the re-baseline leaves the existing rows as they were: the 606 New York
  rows on dev are still `unknown` with no condition. Nothing re-enriches an unchanged chunk yet. The
  dev check (a New York question returns both guides `writes_unconfirmed`, reason
  `partial_jurisdiction`, each with its own words) waits for the re-enrich job (ADR 0044).

## Consequences

The answer contract gains `fact.conditions` and `jurisdiction_reason: partial_jurisdiction` (docs/03).
Every Hartford PDF re-baselines under c3: the CA class label changes and the New York rows gain a scope.
CA "Fence Installation" stops being answered from the New York guides' unscoped rows.
