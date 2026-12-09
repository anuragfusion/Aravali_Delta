# ADR 0028: the extraction schema (document, legend, statement)

Status: **accepted by the owner, 2026-12-04.** Code not yet written; the plan comes separately.
Builds on ADR 0027 (wording table) and ADR 0026 (document scope).

## Why

Each guide so far needed its own reading. The goal is one schema every appetite document is read
into, so a new carrier needs a review, not new code. The schema separates **reading** (what the page
says, verbatim) from **deciding** (what it means in our five levels). A model may read; only code
decides (invariants 7, 12).

## Three levels, extracted separately

| Level | Per document | Read from | A wrong value costs |
|---|---|---|---|
| `document` | 1 | title, cover, footers | every statement in it |
| `legend` | 1 to 5 entries | the legend (pages 1 to 2, or per section) | every cell that uses the mark |
| `statement` | 10 to 10,000 | one per cell, or per prose claim | one answer |

Cost scales with cells, not pages.

## The schema

```json
{
  "document": {
    "carrier": "", "program": "", "document_kind": "appetite | underwriting_guideline | rate | marketing",
    "document_code": "", "effective_date": null, "effective_date_is_inferred": false,
    "jurisdictions": {"mode": "unknown", "included": [], "excluded": [], "expression": null,
                      "resolution": "expanded | blocked_on_reference | unknown"},
    "lob_scope": [],
    "size_segment": {"label": null, "defined_as": [], "evidence": null},
    "size_bands": [],
    "completeness_note": null,
    "can_express_decline": null
  },
  "legend": [{
    "symbol": null, "fill_colour": null, "letter": null,
    "meaning_text": "", "role": "rating | modifier",
    "level": null,
    "adds_coverage": null, "conditionality": null, "applies_to": "all", "page": 1
  }],
  "statements": [{
    "class": {"label_raw": "", "label_core": "", "parents": [], "restrictions": [], "codes": []},
    "lob": {"label": ""},
    "raw_label": "",
    "raw_marks": [], "legend_missing": false,
    "appetite": "unknown",
    "conditionality": null,
    "size_bands": [],
    "routed_to": null,
    "jurisdictions": {"mode": null, "included": [], "excluded": [], "expression": null,
                      "scope": "row | document"},
    "review_reasons": [],
    "provenance": {"page": 1, "evidence_span": "", "method": "deterministic | pattern | llm | vision",
                   "confidence": 0.0}
  }]
}
```

Shared shapes:

- size band: `{"kind": "revenue | tiv_per_building | payroll | employees | power_units", "operator":
  "< | <= | > | >= | between", "value": number or [low, high], "units": "currency | count",
  "currency": "USD | CAD | null", "text": "<verbatim sentence>", "binding": "hard | preferred"}`.
  `preferred` is "ideal accounts under $5M"; `hard` is "eligible only under $5M".
- conditionality: `{"text": "<verbatim>", "kind": "state_guidelines | underwriter_referral |
  size_limit | other"}`.
- class code: `{"system": "NAICS | SIC | NCCI | ISO_GL | state_wc", "code": "", "method": "stated |
  mapped"}`. A code is `stated` only when the page prints it. **No NCCI code is ever derived from a
  NAICS code.**

## Who fills what

| Read (parser, pattern, or a model where the layout is not recognised) | Decided (code only) |
|---|---|
| `meaning_text`, symbol, fill colour, letter; `raw_label`; class and column labels; the verbatim state sentence; size sentences; evidence span and page | `legend.level` and `statement.appetite` from the **confirmed** wording table (ADR 0027); LOB codes; state codes (the jurisdiction parser); `can_express_decline`; `review_reasons`; whether evidence is on the page |

A model's output never sets `level`, `appetite`, tenant, authority or scope (invariant 12). A label not
in the confirmed table gives `appetite: "unknown"` and is queued as a proposed wording.

## Decisions

1. **Six levels: `target`, `acceptable`, `restricted`, `declined`, `not_applicable`, `unknown`.**
   - `restricted`, not `referral`. It is already the name in the database, ADR 0027 and
     `docs/07-resolution.md`, and it is the broader word: it covers "ask the underwriter" and
     "limited appetite". `referral` names only a mechanism.
   - `restricted` is for legends that say *case by case*: Chubb "Qualified - Each Risk Considered On
     its Merits", biBERK "Maybe", Travelers "DEFINITELY MAYBE". AmTrust's "Eligible" is **not**
     restricted. It asks for no referral; it is only less preferred than "Preferred", so it is
     `acceptable` (as ADR 0027 already maps it).
   - `not_applicable` is new: the carrier said the line **does not apply** to the class. It is not a
     gap (`unknown` hides that the carrier said something) and not a refusal (`declined` invents one).
     biBERK "Not Applicable to Industry" moves from `unknown` to it: 332 of biBERK's 1,603 rows,
     most of them in the Professional Liability E/O column. In resolution it is terminal: it never
     competes with another level, it is shown as its own answer.
   - It ships in the D2 migration with the other `appetite_rows` changes, not on its own. Until then
     `unknown` is the safe reading.
2. **`can_express_decline` is computed, never extracted.** `true`: the legend has an entry whose level
   is `declined`. `false`: there is no legend (the Hartford class lists), or every entry is mapped and
   none is `declined`. `null`: a legend exists and some entry is unmapped ("we do not know"), and the
   document gets a review reason. The behaviour of `false` and `null` is the same: **no decline is ever
   produced by a class's absence**. The difference is in the data, and `null` is what goes to review
   (invariant 17). **It is stored**, as `documents.can_express_decline BOOLEAN NULL` (migration 0023),
   so that "why was no decline produced" can be answered later, a changed legend or wording table
   shows as a different value, and `null` ("not mapped") stays distinguishable from `false` ("no
   `declined` entry"). A `completeness_note` ("This is a small sample of total classes") also means
   absence is `unknown`, whatever this field says.
3. **The legend level comes from code** and the wording table. A model gives only `meaning_text`,
   symbol, colour and letter.
4. **A matrix uses no model.** When the legend lookup resolves a cell (`core/chunking/legend.py`,
   `marks.py`), there is nothing left for a model to do. A model is called only when the lookup fails
   (an unrecognised layout) or for prose, and its statements carry `method: "llm"` or `"vision"` and a
   review reason.
5. **`appetite_rows` takes all five jurisdiction modes.** Migration 0022 allowed three
   (`explicit_inclusion`, `varies_unspecified`, `unknown`), matching what `02-schema.md` says for this
   table, while `chunk_ledger` and `vector_store` allow five. So "all states except HI" could be read
   and stored on a chunk but not as a row. A nearly complete answer was being thrown away. The D2
   migration adds `explicit_exclusion` and `all_except`, plus `scope_resolution` and
   `jurisdiction_exclusions` on `appetite_rows`, and the database ties them together:

   | Mode | `scope_resolution` | `jurisdiction_code` |
   |---|---|---|
   | `explicit_inclusion` | `expanded` | a state on every row |
   | `all_except`, `explicit_exclusion` | `expanded` | a state on every row (one row per state left after the exclusions) |
   | `all_except`, `explicit_exclusion` | `blocked_on_reference` | NULL on one row; the exclusions are kept, so a later verified reference value re-expands it |
   | `varies_unspecified`, `unknown` | `unknown` | NULL on one row, and never filled in (invariant 2) |

   A row's scope comes from its chunk's; expansion happens only where the chunk's already did.
   Migration 0023 carries both the appetite CHECK change and these mode changes, plus the
   `documents` column above: one schema change for D2, shipped together on purpose, though the rule
   is one concern per migration.
6. **The smaller changes are accepted.**
   - `review_reasons: []` instead of a boolean.
   - A statement with a review reason is written `quarantined`, never live (invariant 6).
   - `currency` on every money band.
   - `size_segment` at document level: the carrier's own words ("Small Business", "Select Accounts"),
     with numbers only when the guide defines them. "Small" means different numbers to different
     carriers, and we never supply one.
   - Fixed shapes for conditionality and `method`.
   - A note whose scope cannot be told is not a scope value: it is an `unresolved_notes` entry carrying its own review reason, and the row stays live (ADR 0046 amends this decision).
   - A statement's `jurisdictions.mode: null` with `scope: "document"` means the document's scope
     applies. It never means "no state".
7. **`raw_label` stays** (this schema first called it `carrier_label`; one name, renamed in this ADR 2026-12-09, ADR 0047). On biBERK there is no symbol: the word ("Yes", "No", "Maybe") **is** the
   mark. Dropping it leaves the row with nothing to cite. It is `raw_label` in the row's provenance.

## What must not be extracted

- A negated or hedged "all states" ("may not be available in all states"). It is `varies_unspecified`
  with an empty list, never 51 states.
- A state name in text that is not about availability (a postal address, "CT scan", "Texas and
  Washington writing companies").
- A union of two notes that name states for different lines: they are two statements.
- "Appetite differs in CA, FL & NY": that is conditionality, not a list of states written.
- A statement for a class that does not appear. Absence produces nothing, never a `declined` row.
- Anything from a marketing panel or a flyer (`document_kind = marketing`).

## Review queue, in order

1. `legend_missing` (one mark, every cell that uses it)
2. `can_express_decline: null`, or a document with no `completeness_note` decision
3. Statements under the confidence floor
4. Statements whose mode is `all_except` or `explicit_exclusion` (they expand, so an error multiplies)

## Still open (`docs/verify.md`)

- Does a footnote under one segment govern that segment or the whole program?
- Is a mapped NAICS code authoritative enough to filter on?
- Do two guides for one state (NYC and the rest of NY) need a sub-state model?
- What each carrier's "small" means, where the guide does not say.
