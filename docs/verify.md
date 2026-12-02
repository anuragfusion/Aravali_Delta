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
| Level-2 (`carrier_to_agency`) chunks are quarantined as `awaiting_human_confirmation` at insert, so they never go live until a reviewer path exists (Phase D+) | `core/hashing/apply.py` `_initial_state` | Ruled: option (b), ADR 0012. The reviewer path that confirms chunks is not built | Level-2 content is inert until that path is built |
| Uploaded sources (`upload`, `email`) retire absent chunks in the same run, subject to the 30% halt | `core/models/ingest.py` `SourceRow.is_upload` | Product decision on partial uploads | A partial upload that omits rules retires them |


## Audit of 2026-12-03: what the code actually asserts

Method: grep of every `# VERIFY:` marker and of the seeds, migrations, settings, core, api and
worker for jurisdiction lists, regimes, class systems and licensing vocabulary. No marker was
removed and no value was changed. "Depends now" means code or a test that exists today.

### The important correction

The first table in this file lists `seeds/jurisdictions.py` as the place that holds the
monopolistic-state list and the own-class-system list. **It does not.** The seed contains no such
values: it loads 69 jurisdictions (code, country, name, kind) and nothing else, and a unit test
(`test_seed_rows_state_no_unverified_fact`) fails if a regulator, a market flag or a regime is
added. Those claims currently live only in this document, as beliefs. Nothing in code depends on
them. Several other rows above name files that do not exist yet (`core/resolution/placement.py`,
`core/resolution/authority.py`, `seeds/loa.py`, `core/ontology/seed_edges.py`): they describe
where the claim *will* be used.

### Every `# VERIFY:` marker in the tree

| Marker location | Claim it guards | What would settle it | Depends now? |
|---|---|---|---|
| `seeds/jurisdictions.py:6` | Regulator name per jurisdiction | Each regulator's own site | No: column ships NULL |
| `seeds/jurisdictions.py:8` | Monopolistic-state list, per line; every filing regime; per-state class systems | Current regulator or rating-bureau pages (not NCCI/ISO content, which may be licensed) | No: `jurisdiction_line_rules` is empty |
| `seeds/jurisdictions.py:65` | Territories have their own insurance codes, so are loaded but never expanded into | Territory regulator sites | **Yes**: `test_all_states_means_51_never_the_territories` asserts "all states" is 50 plus DC |
| `migrations/versions/0004_carrier.py:26` | AM Best ratings may be licensed content | AM Best terms | No: column is unpopulated |
| `ops/model_catalog.yaml:6` | Catalog model ids drift | Re-read LiteLLM's registry | Yes: the dropdown contents |
| `ops/litellm/config.yaml:7` | Bedrock model ids and regional availability | A live call per alias (done once, 2026-12-02) | Yes: `extract` and `classify` |
| `ops/litellm/config.yaml:53` | The key `turn_off_message_logging` is the right name in the LiteLLM version in use, so prompts are not stored | Read LiteLLM's docs for the pinned version, then confirm in the proxy's spend log that no prompt text is kept | **Yes, and it was not in this file before**: a wrong key name silently keeps prompts, which can contain chunk text and tenant data |

### Domain facts asserted in code with no marker

| Claim | Where | What would confirm or refute it | Depends now? |
|---|---|---|---|
| "All states" means the 50 states plus DC (51), never territories | `seeds/jurisdictions.py` `kind` values, `tests/unit/test_seed_data.py` | Carrier or regulator usage of "all states" and "nationwide" (see the DC/AK/HI row above) | Test only; retrieval does not exist yet |
| DC is a `district`, the five territories are `territory`, Canada has 10 provinces and 3 territories | `seeds/jurisdictions.py` | ISO 3166-2 and Statistics Canada (geography, low risk) | Test only |
| There are exactly five filing regimes: prior approval, file and use, use and file, flex rating, no file | `migrations/versions/0003_reference.py` CHECK (already listed above as "complete enumeration") | NAIC or state material | Schema constraint: a sixth regime is rejected by the database, not mapped wrongly |
| Class systems are exactly NAICS, SIC, NCCI, ISO_GL, state_wc | `0003_reference.py`, `0006_structured.py` CHECKs | Rating bureau and carrier guide usage | Schema constraint |
| Appetite values are exactly target, acceptable, restricted, declined, unknown, and "restricted" is stricter than "acceptable" | `0005_content.py`, `0006_structured.py` CHECKs | A carrier relations manager; the guides themselves, which differ in vocabulary | Schema constraint; the ordering will drive resolution later |
| Appointment types are exactly direct, wholesaler, MGA | `0007_tenant.py` | Agency operations; carrier agreements | Schema constraint |
| SOP rule kinds and directives (prohibit, prefer, require, warn) are a complete set | `0008_sop_rules.py` | Real agency SOPs | Schema constraint; SOP extraction in Phase D |
| Licence type and lines-of-authority codes are free text and free arrays, with no vocabulary seeded | `0007_tenant.py` `licence_type`, `loa_codes` | NIPR and state licensing material | No: deliberately unconstrained so nothing is guessed. Licence matching cannot be correct until a vocabulary exists |
| Boilerplate in carrier documents looks like page numbers, "printed on" lines and `sid`/`token`/`utm_*` URL parameters | `core/hashing/normalise.py` | Run it over real carrier PDFs and HTML and diff the result | **Yes**: a wrong pattern would either miss a regenerated PDF (extra work) or strip real content (silent loss). Tested on synthetic text only. Only explicit page markers ("Page 3 of 12", "- 3 -") are stripped; a bare number on its own line is kept, because stripping it hid a changed limit from Gate 2 (fixed 2026-12-03, normaliser n2) |
| Only US and Canada exist as countries for tenants, carriers and jurisdictions | `0002_tenants.py`, `0003_reference.py`, `0004_carrier.py` CHECKs | Product scope | Schema constraint |

### What currently depends on an unverified domain fact

Only three things in running code lean on a domain assumption: the 51-state definition of "all
states" (a test), the boilerplate patterns in the normaliser, and the vocabularies frozen into
CHECK constraints. The expansion of a jurisdiction, the monopolistic-state list, filing regimes
and licensing vocabulary are all unloaded (NULL or empty), so no answer can yet be wrong because
of them. That changes when `jurisdiction_line_rules` or a lines-of-authority seed is loaded:
each such load needs a sourced row here first.
| A tiny source (below `halt_min_live_chunks`) whose every chunk vanishes in one crawl is treated as a swapped document and halted for review, even though the 30% rule does not apply to it | `core/hashing/delta.py` `_check_halt` | Real crawls of small sources; the crawler's content-shape check for login walls and error pages (Phase C or later) is still unbuilt | A legitimate full restructure of a small source or SOP halts once for review |
| The reviewer path trusts two token claims, `sub` (who) and `role = reviewer` (may review), that the real token issuer has not defined yet | `api/deps/auth.py` `get_reviewer` | Agree the claim names with whoever builds the issuer; confirm a reviewer is an agency user, not FBSPL staff | Who can bring level-2 content live. Wrong claims make review either unreachable or too open |

