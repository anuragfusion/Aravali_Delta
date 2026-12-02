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
