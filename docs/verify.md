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
| LiteParse is Apache-2.0 (read from the installed package's metadata, not from counsel), version 2.21.5, and its Markdown is NOT used because it drops icons | `pyproject.toml`, `core/chunking/parse.py` | Licence text and a legal read; re-run the goldens on every upgrade | Whether we may ship it; every chunk hash changes with an upgrade |
| The legend in a guide defines what its colours mean, and a colour never means anything else (Travelers: JUST RIGHT / DEFINITELY MAYBE / IT'S NOT YOU; Chubb: Strong Appetite / Qualified / Limited or No App / Contact your underwriter). Statements carry the carrier's own wording, not our vocabulary | `core/chunking/legend.py`, `statements.py` | Each carrier's own definitions; Phase D maps wording to our vocabulary with a human check | Every symbol-coded answer. A legend read wrongly reads every cell wrongly |
| A blank cell in a symbol matrix means "nothing stated", not "declined" | `core/chunking/statements.py` | A carrier relations contact for each guide | Whether absence can ever be treated as decline |
| The Chubb matrix is not per state ("Appetite differs in CA, FL & NY and may vary in other locations"), so its rows must reach Phase D with unknown / varies mode and an empty state list | `core/chunking/matrix.py` (footnote carried into every row chunk) | Chubb underwriting guidance | Invariant 2: reading this guide as "all states" would be wrong everywhere |
| Chubb draws an image over some squares: the vector colour is wrong in 2 of 594 cells and the in-cell "+" (E&O) exists only as pixels. The render check reads both from the page (9 cells flagged, 2 corrected, all by eye). Any other carrier may lay images, gradients or transparency differently; a dark symbol of 4%+ of a mark is read as THE legend glyph | `core/chunking/render.py` | Held-out carriers; compare the render check against a person on every new layout | Wrong meaning on silently-covered cells; E&O availability |
| The golden expectations quote row labels and legend wording from third-party guides; whether keeping them in git is allowed is unchecked. The PDFs themselves are not committed | `tests/golden/expected/*.json`, `ops/fetch_samples.py` | Counsel; each publisher's terms | Redistribution of publisher content |
| The row key is the row's own label, and a table's identity is its caption. A new annual edition re-captions ("2024 ..." to "2025 ...") and so replaces every chunk: the engine halts it for review | `core/chunking/chunk.py` | Watch the first edition change on a real source | Whether editions need a year-free section name |
| Word-count x 1.3 stands in for tokens; 512 / 64 are tunables | `core/chunking/tokens.py` | Measure against the embedding and extraction models | Chunk sizes, and whether a limit is ever exceeded |
| Whether the guides' text can be crawled and stored: robots.txt and terms of bolttech.io, chubb.com and nationwide.com were not read | `ops/fetch_samples.py` | Each site's robots.txt and terms | Whether these sources may be ingested at all |
| Pillow (new dependency) decodes the rendered pages; the render uses LiteParse's screenshot at 100 dpi, and colours are matched within 45 per channel | `pyproject.toml`, `core/chunking/render.py` | Re-run the goldens on any parser, Pillow or dpi change | Whether colour matching is too tight or too loose on a new guide |
| The Chubb and Travelers accuracy figures (99.7% / 100% colour, labels checked by eye on a part of the data) were measured on the two guides the parser was built against, so they are best-case | `tests/golden/` | At least three carriers the parser has never seen, scored the same way | Any claim about accuracy in production |
| A lone "+", check mark or asterisk beside a legend swatch defines a symbol, and the same symbol on a mark adds that meaning. An asterisk is also a footnote marker, so it could be read as a symbol where it is not | `core/chunking/legend.py` `GLYPHS` | Each new carrier's legend, read by a person; drop `*` if it ever misfires | A footnote star taken as a legend symbol quarantines the table (loud); a real symbol is missed (reported) |
| An appetite mark is a chromatic shape of 5 to 30 points, and 4+ such marks form a table. Seen only on Chubb (9 pt squares) and Travelers (11 pt icons) | `core/chunking/marks.py` | A held-out set of carrier guides | A carrier with other symbol sizes is missed; the report says `marks_without_table` |
| HELD-OUT SCORE (2026-12-03, first run, no tuning): the parser extracted 0 statements from 3 guides it had never seen, covering about 2,350 appetite cells (CNA 2026 guide, AmTrust small business guide MKT6404, biBERK partner guide 2021). It produced no wrong statements, flagged 2 of 3 as `marks_without_table` (info) and said nothing about biBERK. Causes: AmTrust draws its cells as coloured text glyphs ("■", 504 cells), CNA as a private-use font check mark plus a text key (243 cells), biBERK as letter codes Y / N / O / N/A plus a text key (1,603 cells). Only the vector-shape family (Chubb, Travelers) is handled, so the earlier 99.7% / 100% figures hold for that family alone | `core/chunking/` | Add the three encodings, then re-score on guides not yet seen (candidates: Hartford state guides, Central BOP, Markel, AmTrust BOP MKT6424, Chubb SCI) | Any claim that the parser "works" on carrier guides in general; recall on a new carrier is currently unknown and likely low |
| FIRST-CONTACT SCORE after the symbol-and-key build (2026-12-03): the parser now reads 3 more families (coloured glyphs, font check marks with a key, letters with a key) and reproduces the independent counts on AmTrust (504), CNA (271) and biBERK (1,603). On FOUR guides it had never seen it extracted 0 statements: Markel (cards of bulleted lists, 15 industry cards), EMC (about 737 grey check / cross / star icons on coloured rows, pages 4 to 7), QBE (bullet lists in table cells), Builders Mutual (538 coded cells: coloured letter boxes P / C / U with footnote stars). All four were flagged (3 `no_statements`, 1 quarantined with `unexplained_glyph`); none produced a wrong statement | `core/chunking/` | More carriers; a layout style per failure | Every new carrier layout is a new style: expect to build for each until a general reader (a vision model checked by these reconciliations) exists |
| Key forms and symbol characters are inferred from three guides: `Y=Yes`-pairs, lines that start with a symbol or a lone "X", Unicode "other symbol" and private-use characters as symbols | `core/chunking/legend.py`, `marks.py` | Each new carrier's key, read by a person | A key shape not seen yet is missed (reported) or a bullet taken as a symbol |
| Group headings are bold lines a little left of the row labels; ALL-CAPS starts a group, a later line is a sub-group; a notes column exists when a header sits right of the last mark | `core/chunking/matrix.py` `_sections`, `_notes_zone` | Guides with other heading styles | A heading read as a label, or a note attached to the wrong row |

| VISION FALLBACK (prototype, ADR 0018): one vision-model read per page returned 0 wrong statements on 4 pages with a trustworthy truth (AmTrust 120/120, Travelers 60/60, EMC by eye 150/150, biBERK 84/88) after code checks. Recall fell to 12% on Chubb (row/column count mismatch) and 0% on CNA (legend wording not in page text). Nine pages is far too few to claim a general rate | `core/chunking/vision.py` | Many more pages, read by a person; a second independent reading; the model's own failure modes per carrier | Any decision to use this path for live statements. It is always `needs_review` until then |
| The vision reader trusts a value only if it matches a legend key or meaning that is itself printed on the page; a key shape the model words differently ("green square with P") is matched by its single-character tokens, and, in a table where MORE rows are one value short than are full width, a one-short row is taken to include the label as a column (a lone short row elsewhere is rejected, never shifted) | `core/chunking/vision.py` `_legend`, `_table` | Pages where a legend key is a word, or a table whose first value column is genuinely absent | A table whose rows mostly lack a real first value column, read as shifted (all of its short rows would map one column early, and two reads would agree) |
| TWO-READ AGREEMENT (ADR 0018): on nine pages two reads at 130 and 170 dpi never disagreed, so the check has not yet been seen to catch an error; agreement rules out a one-off slip, not a consistent misreading of the same icon | `core/chunking/vision_compare.py` | Pages with small or similar icons, read by a person; a different second model | Any use of "agreed" as proof a value is right |
| The vision reader accepts a wrapped label when its words appear in order within 40 words of reading order, and treats a lone "*" run as a footnote marker defined by a legend key made only of stars | `core/chunking/vision.py` `PageText._in_order`, `_legend` | Pages with wide tables whose wrapped headers have more than 40 words between lines; footnote keys that are not stars (dagger, letters) | A valid wrapped header refused (visible), or a non-star footnote marker read as part of the value |
| Two-letter codes that are also words or abbreviations (OR IN ME OK HI OH AS ID LA CO MA PA MI MO NE DE AL AR MD and the Canadian ON NB NS PE SK NU NT AB BC MB) are read only in a comma / slash / "and" list or straight after "except", "in", "only", "not in", "states:" | `core/enrichment/jurisdictions.py` `_AMBIGUOUS`, `_CUE` | Real guides; a person reading a sample of chunks that mention such codes | A real state missed (safe: shown as unknown) or a word read as a state (unsafe: false inclusion, e.g. "in OK" meaning "all right") |
| A state or province in a clause with a negation word ("not", "no", "except", "ineligible", "declined") is an exclusion, never an inclusion | `core/enrichment/jurisdictions.py` `_NEGATION`, `_is_negated` | Guides that list states a carrier DOES write after the word "no" or "not" ("No restrictions in CA") | A written state read as refused (safe) or a refused state read as written (unsafe) |
| "All states", "nationwide" and "all U.S. states" mean the 50 states and DC; "all provinces" the 10 provinces; territories only when named | `core/enrichment/jurisdictions.py` `_ALL`, `Reference.universe` | docs/05, a carrier's own definition of "nationwide" | A carrier that says "nationwide" but excludes a state in a footnote is read as writing it everywhere |
| Gazetteer matching reads any state name inside a longer name (a city, a company: "Kansas City", "Washington Mutual") as that state | `core/enrichment/jurisdictions.py` `_name_hits` | A sample of real chunks | A state counted that the text did not mean (unsafe: false inclusion) |
| Abbreviations are read only against the source's country; a source with no country reads no abbreviation | `core/enrichment/reference.py` `Context.country` | Who sets `country` on sources (tier 1) | Every abbreviation ignored for a source with no country (safe, but chunks stay unknown) |
| An effective date is read only after the word "effective"; a numeric date is read only when the day exceeds 12, because month/day order differs between the US and Canada | `core/enrichment/tier2_dictionary.py` | Real guide cover pages | A real date missed (safe) |
| A cover-page date is inherited by every chunk with no date of its own, marked `effective_date_is_inferred` at confidence 0.6 | `core/enrichment/deterministic.py` | Whether a guide's cover date applies to every table in it | A chunk shown with the wrong effective date |
| NAICS codes have 6 digits, SIC and NCCI 4; a code is read only after its system's name | `core/enrichment/tier2_dictionary.py` `_SYSTEMS` | The code-system owners' definitions | A valid code with another length dropped (safe) |
| The classifier maps a row's wording to polarity (target / acceptable / restricted / declined) and to hedged or not; a guide's own words ("Preferred", "Considered", "Undesirable", "Not a market") are mapped by a model and checked only for being quoted, not for being the right tier | `core/enrichment/tier3_classifier.py` | A person labelling a sample of rows per carrier, and how each carrier's wording maps | A row tagged `target` that the carrier meant as acceptable; resolution would rank it wrongly |
| Classifier fields are stored with a fixed confidence of 0.8; a model's self-reported confidence is not calibrated, so no per-row value is asked for | `core/enrichment/run.py` `CLASSIFIER_CONFIDENCE` | A labelled sample to measure real accuracy per field | Anything that sorts or thresholds on `confidence` for classifier fields |
| A quarantine whose reason starts `enrichment_` is retried on the next crawl that changes the document, and an unchanged document is never retried | `core/db/repositories/ledger.py`, `core/hashing/apply.py` | The metadata re-enrichment run (step 3) | A chunk that failed once stays quarantined while its document is unchanged |
