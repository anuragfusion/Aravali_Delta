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

## Authentication (ADR 0031)

FBSPL's own auth service issues the tokens; Aravali only verifies them (signature with the issuer's PUBLIC
keys from JWKS, `iss`, `aud = "aravali"`, `exp`). Algorithms RS256 and ES256 only: never HS256, never
`none`. Aravali holds no signing key. Claims: `sub`, `role` (`agency_user | agency_reviewer |
fbspl_reviewer | service`), `tenant_id`, optional `business_unit_id`, `iat`, `exp`, and a `kid` in the header.
`tenant_id` is REQUIRED for the agency roles and FORBIDDEN for `service` and `fbspl_reviewer`; a
violation is a 403 at the token check, `GLOBAL` is always refused. Agency endpoints take only agency
tokens; platform endpoints take only their own platform role. 401: not a valid token. 403: a genuine
token that says something Aravali refuses. 503: no key set we may trust (fail closed).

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
  "as_of": null,
  "include_unconfirmed": false,
  "order": "state"          // "state" | "topic" (ADR 0083)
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
    "citation": {"source_id":"…","document_id":"…","page":12,
                 "structural_path":"§3 > Table 2 > row 14",
                 "effective_date":"2026-04-01","effective_date_is_inferred":false},
    "scope": "global | tenant | group",
    "jurisdiction_match": "stated | excluded | not_in_exclusion_list | unstated | null"  // ADR 0075
  }],
  "unstated_chunks": [],      // same shape as chunks: the requested carriers' chunks whose guide names no
                              // states (ADR 0072). Never a match for the requested states, never a verdict's basis
  "unconfirmed_chunks": [],  // empty unless include_unconfirmed; a chunk as above, plus
                             // "jurisdiction_status":"not_established", "jurisdiction_reason":"guide_names_no_states",
                             // "not_established_for":["US-TX"]
  "resolution": {
    "jurisdiction_basis": "request | tenant_licensed_set",
    "skipped": null,        // "no_class_label" | "no_licensed_jurisdictions" | "no_carriers": the question could not be asked
    "gaps": [],             // carrier-level, when no line is named and no row names one; each carries
                            // "evidence": [chunk_id] when a chunk may hold the answer (scope_unresolved)
    "citations": [],        // the chunk behind every statement a verdict names (see include_global); each
                            // {statement_id, chunk_id, status, authority, citation, text}
    "truncated": null,      // {"matched": 25, "resolved": 20}: carriers cut by the cap, never silent
    "lines": [{             // one per line of business; a line is never merged into another
    "lob_code": "GL",
    "results": [{
      "jurisdiction": "US-TX",
      "carrier_id": "…",
      "fact":           {"verdict":"writes|declines|restricted|*_unconfirmed|not_written|not_applicable|not_established|unresolved",
                         "winner":"chunk_id|row_id|null",
                         "basis":["chunk_id"], "reason":"…",
                         "flags":["applicability_conflict"],
                         "context":["chunk_id|row_id"],    // evidence that is no verdict (a decline's exception)
                         "jurisdiction_status":"confirmed|not_established|null",
                         "jurisdiction_reason":"guide_names_no_states|partial_jurisdiction|null",
                         "conditions":[{"kind":"note|restriction|partial_jurisdiction",
                                        "text":"…", "statement_ids":["row_id"]}],
                         "document_disclaimers":[{"kind":"document_disclaimer", "text":"…",
                                                  "statement_ids":["row_id"]}],
                         "unresolved_notes":[{"kind":"note_names_another_line|note_scoped_to_other_line|marker_without_meaning|row_note_unmatched_acronym|star_without_note|several_star_notes|exclusion_not_applied",
                                              "text":"…", "target_lob":"GL|null", "statement_ids":["row_id"]}]},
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
    "matrix": {"carrier_id": {"US-TX": "writes|writes_unconfirmed|…"}},
    "intersection": ["carrier_id"], "order": ["carrier_id"],
    "unconfirmed": {"carrier_id": ["US-TX"]},   // answered only by a guide that names no states, or covers part of the state
    "conflicts": [{"axis":"fact|recommendation","winner":"id","loser":"id",
                   "reason":"authority|recency|specificity|restrictiveness|confidence|sop_overrides_recommendation"}],
    "gaps": [{"code":"no_appetite_established|scope_unresolved","jurisdiction":"US-WY","carrier_id":"…"}],
    "notices": [{"code":"commission_disclosure|sop_stale|binding_warning|compliance_warning|submission_checklist",
                 "must_display":true, "rule_id":"…", "params":{}}]
    }]
  },
  "timings_ms": {"embed":0,"search":0,"fetch":0,"assemble":0,"resolve":0}
}
```

`resolution.lines[*].notices[*].must_display = true` is a contract: the consumer must
surface it (`compliance_warning` and `commission_disclosure` are always true).
All free-text `reason` fields are for humans; machines act on `code`/`verdict`.

`fact.conditions` is what the document attaches to the answer, in its own words (ADR 0043): `note` (a
footnote or footer), `restriction` (printed inside a class label, e.g. "Excl General Liability"),
`partial_jurisdiction` (the guide covers part of the state, e.g. "New York City"). It is the union over
the winner and the statements that agree with it, each condition naming the statements that carry it;
a loser's conditions are not shown. A condition is surfaced, never applied: it does not change the
verdict. A note is a condition only if it is about this row (ADR 0046). Two fields beside it, never
mixed in: `document_disclaimers`, a note every row of the document carries, shown once; and
`unresolved_notes`, a note whose scope the document does not settle, with the reason as its `kind` and
the line it is about as `target_lob`: "we do not know where this note applies", shown and never hidden.
`jurisdiction_reason: partial_jurisdiction` means the state is named but the coverage inside
it is not whole, so the verdict is `*_unconfirmed`, never `confirmed`.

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
- **`unconfirmed_chunks` is text from guides that name no state (ADR 0059).** It is returned only when
  `include_unconfirmed` is true, up to `k` items, GLOBAL guides only, and only for a state, the district
  or a province in the carrier's own country: never a territory. It is never in `chunks`, and it changes
  no verdict, gap or chunk. Text that names any state but whose scope could not be read is in neither
  list. `not_established_for` lists the asked states it is NOT confirmed for. The
  consumer must show that label with the text. A consumer that caches must put the flag in its own key:
  `cache_token` covers what was read, not how it was asked.
- An empty `chunks` array with a populated `gaps` is a correct, successful
  response. Never pad it.
- `unstated_chunks` (ADR 0072) holds the chunks of the requested carriers whose
  guide does not state where it applies. They are not chunks for the requested
  states (invariant 2): the consumer must present them as "not confirmed for
  this state", never as an answer for it. They come back only when every
  requested jurisdiction is a state or DC, and resolution never reads them.
- `jurisdiction_match` (ADR 0075) says how each chunk meets the requested
  jurisdictions: `stated` (its territory includes one: a match), `excluded`
  (its own text names one as an exception: returned in `chunks` for it, and it
  NEVER means the chunk applies there), `not_in_exclusion_list` (it lists
  exclusions, none of them requested: in `unstated_chunks`, never included),
  `unstated` (it states nothing: in `unstated_chunks`), or `null` when no
  jurisdiction was requested. Only the chunk's own words are read; nothing is
  carried from one state to another.
- `order` (ADR 0083): `"state"` (default) returns the matches in `chunks` and the
  guides naming no states apart, as above. `"topic"` runs one search over both
  and ranks them together by relevance in `chunks`; `unstated_chunks` is then
  empty and `jurisdiction_match` is the only thing that says which chunk is a
  match. A chunk stated for other states only is never returned in either order,
  and a request naming a territory gets the same chunks in both.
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
the same resolver), plus the structured rows (`rows`, each `relation = matched | unscoped | excluded`, with
`source_chunk_id`, page and `document_id`) and the `cache_token`.
`POST /v1/feedback` — a confirmation signal about a retrieval (which chunks were
cited, thumbs up/down). It carries no answer text.
`GET /healthz`, `GET /readyz` — readyz fails if the corpus has not been
crawled inside its expected window.

`POST /v1/tenants` (`{id, name, country}`; 201, 409 for an existing or retired id) and
`DELETE /v1/tenants/{id}` (`{confirm_id}` repeating the id; returns the per-store receipt) take a **service**
token only (ADR 0034).

**Phase G2 endpoints (ADR 0037).** Invariant 18: an agency token's tenant comes only from the JWT; a
service token narrows its global scope to one tenant by a **path segment** only, never body, header
or query.

| Endpoint | Token | Notes |
|---|---|---|
| `GET /v1/documents?carrier_ids=&cursor=` | agency | own tenant + GLOBAL, RLS-scoped; a tenant in query/header is 403 |
| `GET /v1/changes?since=&cursor=` | agency | live, confirmed `appetite_rows` only (a level-2 row appears once confirmed); `since` is ISO 8601, exclusive, required (bare epoch is 400); each change carries `jurisdiction_mode`, so a null `jurisdiction_code` is never "all states", and `placement: {status: not_evaluated, reason: outside_resolution}` (not an answer path; invariant 13) |
| `GET /v1/admin/tenants/{tenant_id}/documents`, `…/changes` | service | the same reads, narrowed to the tenant in the path (`GLOBAL` allowed) |
| `GET /v1/admin/ops?status=&limit=&offset=` | service | one row per source across every tenant, operational metadata only: source status and health, failure count, chunk counts, open runs and the oldest, last run outcome and halt reason. Never chunk or SOP text, never a tenant source URL (it can name the agency's document); a GLOBAL source's URL is shown. Problems first (halted, failing, review, no_rows, rows_dropped, degraded, blocked, pending, unsupported_format, parked, no_document, disabled, ok; `blocked` is a 403/451 from the crawler's location, `unsupported_format` an HTML source with no document yet (switched off, or never read), `parked` registered and never fetched, `no_document` registered from the source list, active, and no document ever came of it: four coverage gaps, each counted apart; `no_rows` a GLOBAL source with a live document and no live appetite rows that no person declared prose, `rows_dropped` a new document whose rows fell under `rows_fell_ratio` of the previous one's, ADR 0048); a disabled source is `disabled` whatever its last run did; `status=` narrows to one; any other query parameter is 422. `appetite_conflicts` is beside the rows: one entry per (class, line, state) of one carrier and one authority that two live statements answer differently; `[]` is the expected answer, the first entry is the first to be known (owner 2026-12-09). `prose_declared_sources` counts the sources a person declared prose: every escape hatch is counted (ADR 0048). **A view, not an alert**: a stuck run shows here, nothing here tells anyone |
| `GET /v1/jobs`, `GET /v1/jobs/{run_id}` | service | a halted run's detail re-derives a chunk-level diff sample (20 retired/added/replaced, 200-char previews) from the SAME stored bytes; bytes gone is 410, never a fresh fetch |
| `POST /v1/jobs/{run_id}/release` `{decision: approve\|reject, note}` | fbspl_reviewer | approve: 202 `{release_run_id}`; reject: 200, source back to `active`. 404 unknown, 409 `not_decidable` / `drift`, 410 `bytes_gone`. Both decisions write `audit_log` |
| `POST /v1/ingest/global` `{source_id}` or `{url, carrier_id}` + `pdf_base64` | service | 202 `{run_id, source_id}`; server-generated object key. 413 too large, 422 not a PDF / too many pages, 404 unknown source or carrier, 409 `source_busy` or `carrier_mismatch` (the URL is registered to another carrier), 503 enqueue failed (the run is closed `error`) |

A halted run is decidable only when it has a `proposed_diff`, its source is still `halted`, it is the
latest such run for the source, and it is undecided or its release run failed. A release run applies
only the diff the reviewer approved: its counts and parser/normaliser versions are compared with the
halted run's, and any difference ends it `halted: release_drift` with nothing stored. It skips the 30%
halt only; the every-chunk-absent halt still applies. A failed release is retried by approving again,
which revives the same release row.

**What `resolution` does when a request is incomplete (ADR 0029, owner rulings 2026-12-07):**
- No `class_label`: resolution is skipped (`skipped: "no_class_label"`), the chunks still come back.
- No state asked, and no licensed jurisdiction in the searched scope: `skipped:
  "no_licensed_jurisdictions"`. Not a carrier gap: a configuration fact (owner ruling 2026-12-08).
  Checked before carriers, because discovery needs states.
- No `carrier_ids`: the carriers are those with a live `appetite_rows` row for the class and states (exact
  SQL, never chunks), at most `max_resolved_carriers`, best appetite first then carrier id; a cut is
  reported as `truncated`. `skipped: "no_carriers"` only when that discovery ran and found none: the
  bundle records whether it ran (`Discovery`), and an empty carrier list alone never says so.
- No `lob_codes`: each line of the matching rows is resolved on its own. If no row names a line, the
  question was still asked and nothing answered it: a carrier-level `gaps` entry per carrier and state,
  by the same two checks as any gap (no row, and no covering chunk; a covering chunk with no line tag is
  `scope_unresolved`). `skipped` is only for a question that could not be asked.
- `citation` carries `source_id`, `document_id` (the document version), page, path and the document's
  `effective_date` with `effective_date_is_inferred`. `fetched_at` is not yet on the chunk read.
- **`include_global=false` shortens the chunk list only.** It does not change what resolution decides,
  because an answer that ignored the carrier's published position is not an answer. Every statement a
  verdict names (winner, tied, losers, context) is cited in `resolution.citations`, keyed by
  `statement_id`, whatever `include_global` says: a verdict never appears without its source (invariant 11).
  A chunk retired between deciding and citing is listed with `status: "retired"` and no citation; the
  verdict stays, visibly marked, never uncited.
- **A citation entry is `{statement_id, chunk_id, status, authority, citation, text}`.** `text` is the
  chunk's printed text: present for a live statement source, null for a retired chunk and always null for
  gap evidence (`statement_id` null; it can list hundreds of chunks). It is data, never instructions
  (invariant 12). It is present whatever `include_global` says, and for an `_unconfirmed` verdict whose
  chunk is never in `chunks`. The state status lives on the verdict's `jurisdiction_status`, not on the
  citation.
- **Every chunk and every appetite row carries `placement` (required, never absent):**
  `{"status": "resolved"}` points at `resolution.lines[].results`; `{"status": "not_evaluated", "reason":
  "no_carrier" | "outside_resolution" | "truncated"}` says why no licence or appointment check happened
  (`truncated`: the carrier was cut by the cap). Full placement is not repeated on each chunk (invariant 13).
- `cache_token` is an HMAC with a server secret over the epochs of every scope the request could read: for
  an unnarrowed search that is every GLOBAL carrier, not only the resolved ones. It exposes no counter.
