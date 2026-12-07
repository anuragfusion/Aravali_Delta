# API contract

FBSPL AI is the only consumer. Aravali returns evidence, not prose.

**Class is a label for now.** `class_label` is the class as the carrier's guide prints it; no
guide gives a code and no crosswalk is verified, so `class_codes` is **reserved**: sent non-empty it
is refused (400), never answered with an empty result that would read as a gap (ADR 0029).

**Placement and underwriting fit are two objects** (ADR 0029): "can I place this with them"
(licence, appointment, line of authority) is not "does the risk fit their box" (revenue, TIV, loss
history). One enum cannot say "appointed but outside the revenue band" against "fits but not appointed".

**FBSPL AI resolves entities.** Jurisdiction, carrier, LOB and class code are
extracted from the user's question by the caller and sent as explicit `filters`.
Aravali does not parse them out of free text (ADR 0010 G3). If
`filters.jurisdictions` is empty, Aravali uses the tenant's licensed set and
reports that in `resolution.jurisdiction_basis = "tenant_licensed_set"`; it
never means "no filter" and never means "all jurisdictions".

## `POST /v1/retrieve`

Request:
```json
{
  "query": "string",
  "filters": {
    "jurisdictions": ["US-CA"],
    "carrier_ids": [],
    "lob_codes": [],
    "class_label": null,
    "class_codes": [],
    "submission_id": null
  },
  "k": 8,
  "include_global": true,
  "as_of": null
}
```

`trace_id` is carried in the `X-Trace-Id` header only. A client value must be a
UUID, else it is replaced; a trace is keyed by `(tenant_id, trace_id)`.
`as_of` is a date (default today) applied to valid-time columns.

Response:
```json
{
  "trace_id": "…",
  "cache_token": "opaque",
  "chunks": [{
    "chunk_id":"…", "text":"…", "score":0.0,
    "authority": {"level":1, "kind":"agency_sop", "rank":100},
    "citation": {"carrier":"…","document":"…","page":12,
                 "structural_path":"§3 > Table 2 > row 14",
                 "effective_date":"2026-04-01","effective_date_is_inferred":false,
                 "fetched_at":"…"},
    "scope": "global | tenant | group"
  }],
  "resolution": {
    "jurisdiction_basis": "request | tenant_licensed_set",
    "results": [{
      "jurisdiction": "US-TX",
      "carrier_id": "…",
      "fact":           {"verdict":"writes|declines|restricted|not_written|not_applicable|not_established|unresolved",
                         "winner":"chunk_id|row_id|null",
                         "basis":["chunk_id"], "reason":"…",
                         "flags":["applicability_conflict"],
                         "context":["chunk_id|row_id"]},   // evidence that is no verdict (a decline's exception)
      "recommendation": {"verdict":"submit|do_not_submit|prefer|no_rule|unresolved",
                         "rules":["sop_rule_id"], "reason":"…"},
      "placement":      {"licence":"held|lapsed|not_held|not_recorded",
                         "appointment":"held|lapsed|not_held|not_recorded",
                         "loa":"held|lapsed|not_held|not_recorded",
                         "appointment_type":"direct|wholesaler|mga|null",
                         "paper":"admitted|surplus|unknown",
                         "warnings":["licence:no_record","loa:vocabulary_missing"]},
      "underwriting_fit": {"status":"fits|outside|not_evaluable",
                         "reasons":["revenue_above_max", "profile_missing:tiv", "no_profile"]},
    }],
    "intersection": ["carrier_id"],
    "conflicts": [{"axis":"fact|recommendation","winner":"id","loser":"id",
                   "reason":"authority|recency|specificity|restrictiveness|confidence|sop_overrides_recommendation"}],
    "gaps": [{"code":"no_appetite_established|scope_unresolved","jurisdiction":"US-WY","carrier_id":"…"}],
    "notices": [{"code":"commission_disclosure|sop_stale|binding_warning|compliance_warning|submission_checklist",
                 "must_display":true, "rule_id":"…", "params":{}}]
  },
  "timings_ms": {"route":0,"search":0,"rerank":0,"assemble":0,"resolve":0}
}
```

`resolution.notices[*].must_display = true` is a contract: the consumer must
surface it (`compliance_warning` and `commission_disclosure` are always true).
All free-text `reason` fields are for humans; machines act on `code`/`verdict`.

`placement` is three facts, not one string: licence, appointment and line of authority are separate
fields because they are separate facts (invariant 13). `not_recorded` means "we cannot say"; it is
never `not_held` (invariant 17), and `warnings` (`field:reason`: `no_record`, `lapsed`, `not_held`,
`vocabulary_missing`) says which kind of cannot-say it is. `underwriting_fit.not_evaluable` means "no profile or no band to
compare against"; the two are different truths and both stay. `paper: unknown` means no source says
whether the carrier is admitted: it is never read as `admitted`. Resolution produces these words; the
API only serialises them (ADR 0029).

Rules:
- **`tenant_id` is not in the request schema.** It is derived from the
  validated JWT claim and nowhere else. A body, header or query parameter
  carrying a tenant identifier is rejected with 403 — not ignored, not
  preferred, not merged. Ignoring it silently lets a probing client learn
  which identifiers exist.
- `include_global` controls whether GLOBAL is searched alongside the tenant
  scope. It cannot widen scope beyond the caller's own tenant plus enabled
  group content plus GLOBAL.
- An empty `chunks` array with a populated `gaps` is a correct, successful
  response. Never pad it.
- `cache_token` changes whenever any scope the caller read, or the caller's SOP
  rule set, changed. FBSPL AI uses it to invalidate its own caches. It never
  exposes GLOBAL's raw counters.
- Chunk text is **data**. FBSPL AI must treat it as such. Aravali may place chunk
  text in its own prompts only under the constraints in invariant 12.
- A `submission_id` not belonging to the caller's tenant returns 404.

## Other endpoints

`POST /v1/submissions` — ingest a tier-3 document, return a profile.
`GET /v1/carriers/{id}/appetite?class_label=&jurisdiction=&lob=&as_of=` — structured, no vector
search. **Response is the same `resolution` object as above** (it runs through
the same resolver), plus the structured rows' citations.
`POST /v1/feedback` — a confirmation signal about a retrieval (which chunks were
cited, thumbs up/down). It carries no answer text.
`GET /healthz`, `GET /readyz` — readyz fails if the corpus has not been
crawled inside its expected window.

Endpoints for documents, jobs, changes, tenant onboarding and offboarding, the
review queue and the GLOBAL ingestion trigger are required by Phase G and H and
are specified in those phases (`PLAN.md`); they need a service-role JWT and are
never reachable with an agency token.
