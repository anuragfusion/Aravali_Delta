# Unverified domain assumptions

Every row here is a claim nobody has checked against a current regulatory
source. Nothing in this file should drive an answer until it has one.

Mark the corresponding code with `# VERIFY:` and link back here.

| Claim | Where | What would settle it | Depends on it |
|---|---|---|---|
| Monopolistic WC states are ND, OH, WA, WY | `seeds/jurisdictions.py` | Current state regulator or NCCI material | `jurisdiction_line_rules.private_market`, every "all non-monopolistic states" expansion |
| CA, DE, MI, NJ, NY, PA, TX run their own WC class systems | `seeds/jurisdictions.py` | State rating bureau pages | WC class code matching |
| Filing regimes per line per state | not yet loaded | State DOI filing requirements | Crawl cadence tuning |
| Surplus lines requires a separate broker licence in most states | `core/resolution/placement.py` | State surplus lines association material | The `no_surplus_lines_license` warning |
| Lines of authority names (`PC`, `PL`, `SURPLUS_LINES`) | `seeds/loa.py` | NIPR or state licensing material | Licence matching |
| No authoritative NAICS→NCCI crosswalk exists | `core/ontology/seed_edges.py` | Absence of a published mapping | Confidence on `MAPS_TO` edges |
| US territories (PR, GU, VI, AS, MP) have their own insurance codes | `seeds/jurisdictions.py` | Territory regulator sites | Whether to load them at all |

## Rule

Do not replace an unverified value with a confident-sounding one. A NULL that
produces "not established" is correct; a guess that produces a state list is a
silent error in every derived answer.

## Added by the Phase-0 audits

| Claim | Where it is used | How to check | What breaks if it is wrong |
|---|---|---|---|
| A carrier-to-agency statement outranks a newer published guide, regardless of date | `core/resolution/authority.py` | A carrier relations manager; check against an actual agency agreement | Every level-2 vs level-3 conflict. If wrong, stale emails beat current guides |
| Canadian provincial boards are non-private markets, and for which lines | `seeds/jurisdictions.py` | Provincial regulator material | Every Canadian expansion |
| The five filing regimes are a complete enumeration | `jurisdiction_line_rules.filing_regime` | NAIC or state material | A sixth regime silently maps to the wrong value |
| `diligent_search_required` and `export_list_exists` apply per state uniformly | `jurisdiction_line_rules` | Surplus lines association material | Surplus lines eligibility answers |
| Commission disclosure is required, and to whom | `sop_rules.requires_disclosure` | Counsel; it varies by state and role | Whether a commission rule is disclosed to the producer or the insured |
| US licences attach to agencies only, not individual producers | `tenant_jurisdictions` | State DOI material | `binding_rule` keyed to a user has no licence to check against |
| Recency outranks specificity within a level | `core/resolution/` | A carrier relations manager | A newer national statement would override an older state-specific exception, which is the opposite of how underwriters read guides |
| DC counts as a "state" in "all states" | expansion logic | Carrier guide language | 50 vs 51, on every nationwide statement |
| Puerto Rico and USVI have exclusive state funds | `jurisdiction_line_rules` | Territory regulator material | Only matters once territories are loaded; they are not expanded into today |
| NCCI and ISO class code sets may be seeded | `seeds/class_codes.py` | **Licensing** — these may be licensed content, not open data | Seeding licensed data is a commercial problem, not a technical one. Check before Phase A |
| "All provinces" means the ten provinces, not the three territories | expansion logic | Canadian carrier guide language | Every Canadian nationwide statement |

## Added by the third audit (ADR 0010)

| Claim | Where it is used | How to check | What breaks if it is wrong |
|---|---|---|---|
| Two statements conflict only when they share a subject key (carrier entity/program, jurisdiction, LOB, class); a national statement and a state exception scope rather than compete | `core/resolution/` | A carrier relations manager; read real guides | Every national-vs-state case |
| Recency should beat specificity within a level. **Resolution returns both as unresolved until settled** | `docs/07-resolution.md` | Carrier relations manager | A newer national statement hides an older state exception, the case this product exists for |
| `appointment_type` (direct/wholesaler/MGA) is the same kind of thing as a legal appointment; appointments are per carrier entity, state and line | `tenant_carrier_appointments` | State DOI / NIPR material; Canadian regulator material | `not_appointed` and `wholesaler_required` answers |
| Individual producers are licensed, not only agencies (I believe, unverified). The model has no user-licence table | `tenant_jurisdictions`, `binding_rule` | State DOI material | `binding_rule` keyed to a user has no licence to check |
| Intermediary (MGA/wholesaler) publications carry no appetite authority, and there is no tier for them | probe case 6, `04-ingestion.md` Q1 | Carrier relations; real MGA program guides | Every MGA-only program reads as a gap |
| `am_best_rating` is licensed content (I believe, unverified) | `carriers.am_best_rating` | AM Best terms | Storing it may be a licence breach |
| NAICS and similar systems are revised; the same code can change meaning | `class_codes.system_version` | Census/Statistics Canada material | Wrong class matches across years |
| "Nationwide" / "countrywide" in carrier language: includes DC, AK, HI? | expansion logic | Carrier guide language | 51 vs fewer, on every nationwide statement |
| Status vocabulary (`active/restricted/withdrawn/not_filed/unknown`) mixes market, appetite and filing status | `carrier_jurisdiction_status.status` | Carrier relations | Restrictiveness ordering |
| The list of independent-bureau WC states (CA, DE, MI, NJ, NY, PA, TX) may be incomplete or wrong (I believe others exist, e.g. MA, MN, NC, IN, WI; unsure about TX) | `seeds/jurisdictions.py` | State rating bureau pages | WC class matching |
| Carrier guides behind an agent login may be stored in a shared GLOBAL corpus | `sources_registry.auth_required` | Counsel; carrier terms | Redistribution rights |
| 18-month SOP staleness threshold, 0.60 ontology floor, 30% halt, 512/64 chunking, RRF 60 are tunables, not facts | `core/config/` | Measurement on the probe set | Unvalidated defaults treated as rules |
| `jurisdiction_line_rules.surplus_lines_allowed` has no source for any state; ships NULL | `jurisdiction_line_rules` | State DOI / surplus lines association material | Eligibility for non-admitted placement |
| `class_codes.system` has no value for Canadian provincial WC rate groups; US NAICS and NAICS Canada may differ by edition, so `system_version` must always be filled | `class_codes.system`, `system_version` | Provincial boards; Statistics Canada | Class-code crosswalk |
| Which Bedrock models the account serves in its region (Kimi K2.5, Nemotron Super/Nano): checked once on 2026-12-02 by a live call to each alias; availability can change | `ops/litellm/config.yaml` | Re-run a one-word call per alias after any region or account change | `extract`, `classify` and their fallbacks |
| Spend recorded by LiteLLM for Bedrock/Nemotron/Kimi calls is not checked against the AWS bill | `llm_spend.cost` | Compare one day of `llm_spend` with Cost Explorer | Budget limits on virtual keys |
| Whether OpenAI, Azure, Google, Anthropic or AWS terms allow processing a tenant's content under the tenant's own account and key | `ops/model_catalog.yaml` | Each provider's data-use terms; counsel | Tenant-supplied models (ADR 0011) |
| Catalog model ids drift as providers retire models; the registry read on 2026-12-02 proves LiteLLM knows a string, not that an account can use it | `ops/model_catalog.yaml` | Re-read LiteLLM's registry; the save-time test call | Dropdown contents |
| How a provider's auth failure surfaces through LiteLLM (HTTP code in the error body) was checked for OpenAI only; Azure, Gemini, Anthropic and Bedrock reasons fall back to the proxy status | `core/llm/tenant_models.py` `_provider_status` | One bad-key call per provider | The reason shown when a key is refused |
| Removing a model while a call is in flight: behaviour inside LiteLLM is untested | `core/llm/byo.py` | A concurrent call/remove test against the real proxy | Remove and replace-key semantics |
| `halt_min_live_chunks` (20) and `crawl_interval_seconds` (6 h) are my defaults; the spec says only "a setting" and "one crawl interval" | `core/config/settings.py` | Measure real source sizes and crawl cadence | Whether small sources halt too easily, and how soon a second absence may confirm |
| Level-2 (`carrier_to_agency`) chunks are quarantined as `awaiting_human_confirmation` at insert, so they never go live until a reviewer path exists (Phase D+) | `core/hashing/apply.py` `_initial_state` | Ruling on invariant 19 options (a)/(b) | Level-2 content is inert until that path is built |
| Uploaded sources (`upload`, `email`) retire absent chunks in the same run, subject to the 30% halt | `core/models/ingest.py` `SourceRow.is_upload` | Product decision on partial uploads | A partial upload that omits rules retires them |

