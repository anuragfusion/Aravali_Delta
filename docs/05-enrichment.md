# Metadata enrichment

Enrichment happens per field, not per document. A document is not one LLM
call; it is a set of fields, each with its own cheapest reliable method and
its own provenance.

## Four tiers, cheapest first

| Tier | Method | Fields |
|---|---|---|
| 1 | Deterministic | carrier_id, source_type, country, mime, page_count, fetched_at, structural_path |
| 2 | Pattern / lookup | jurisdictions (ISO lookup from names and abbreviations), class codes, effective dates, revenue and TIV bands, currency |
| 3 | Classifier | document_kind, appetite polarity per row, conditionality |
| 4 | LLM | only fields tiers 1–3 could not fill, batched per document |

A table row that carries cells is not sent to tier 3: its appetite comes from the table read and the
wording table, and its chunk-level tags stay empty (ADR 0035).
Tier 3 as a whole is off by default (`classify_enabled`): nothing reads its tags today and only appetite
guides are ingested. Turn it on when another document type is (ADR 0035, addendum).

A field filled at tier 1 is never sent to tier 4. Running an LLM over an
entire appetite guide to extract what a regex already found is the most common
way these pipelines become unaffordable.

## Provenance per field

Every enriched field carries `{value, method, confidence, evidence_span}`.
`method` is one of `deterministic | pattern | classifier | llm | human`.
Without this, a wrong jurisdiction list cannot be traced to the step that
produced it, and the fix is a guess.

## Jurisdiction modes

This is where most appetite systems quietly lie.

| Mode | Meaning | `jurisdictions` array |
|---|---|---|
| `explicit_inclusion` | "We write in CA, TX, FL" | those three |
| `explicit_exclusion` | "All states except NY" | expanded, minus NY |
| `all_except` | "Nationwide except monopolistic" | expanded, minus the excluded set — **only if that set is verified** |
| `varies_unspecified` | "Varies by state" | **empty** |
| `unknown` | nothing stated | **empty** |

### "All states" does not mean all 56 rows

`jurisdictions` holds 56 US rows, five of which are territories. Expansion of
"all states" covers `kind IN ('state','district')` only — 51 — and never the
territories. Guam is not implied by "all states except Hawaii"; a producer
asking about Guam would otherwise be told a carrier writes there on the
strength of a sentence that never mentioned it.

A territory enters a jurisdiction array only when the document names it.

### Expansion requires a verified reference value

`all_except` and `explicit_exclusion` expand by subtracting a set that comes
from the reference tables. If the reference value needed for that subtraction
is NULL — and `jurisdiction_line_rules.private_market` ships NULL until
someone verifies it — the expansion **does not happen**. The same applies
when the line of business is unknown: `private_market` is per line, so a
chunk with no LOB cannot subtract a per-line set, and must not try. The chunk keeps the
original expression, stores an empty array, and resolution returns an
unresolved jurisdiction scope.

A NULL reference value is "nobody has checked". It is never read as false.
Expanding "all states except monopolistic" against NULLs produces all 56,
which is a fabrication dressed as a complete answer.

Once `docs/verify.md` is satisfied for a value, expansion using it turns on.
Until then it is off, and the gap is visible.

Required test: `test_null_reference_value_is_not_false`.

The last two modes store an empty array and the mode. They do **not** expand to all
56. An empty array plus a mode means "we do not know", which surfaces as a
coverage gap. An expanded array means "we checked", which would be a
fabrication. Teams conflate these and then cannot explain why the system
recommended a carrier in a state it does not write.

## Class codes

Store the system with the code, always. Split multi-code cells. Do not infer
an NCCI code from a NAICS code — there is no authoritative mapping, and a
wrong WC class code is a mispriced policy. If a mapping is stored it is an
edge with `confidence` and `source`, surfaced to the user as an inference.
