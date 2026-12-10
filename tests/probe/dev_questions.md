# Probe set: the 25 drafted questions (the half the builder may tune against)

DRAFT for the owner to check. The held-back half is written by the owner from questions producers
actually ask, and is never shown to the builder.

Every fact below comes from the five real guides in `tests/fixtures/samples/` (fetched by
`ops/fetch_samples.py`). Nothing is invented. Each was checked by looking at the rendered page, or
(where it is a sentence, not a cell) against the extracted page text. "Corpus" says whether the
evidence text exists in at least one chunk. Four rows were LOST (no retrieval could ever find them) until
the parsing fixes of 2026-12-03; `tests/golden/test_probe_evidence.py` now fails if any is lost again.

Short names: AmTrust = `amtrust-small-business-appetite-guide-mkt6404.pdf`; biBERK =
`biberk-appetite-guide-commercial-lines-2021.pdf`; Chubb = `chubb-small-business-appetite-guide-2024.pdf`;
CNA = `cna-small-business-2026-appetite-guide.pdf`; Travelers = `travelers-select-accounts-appetite-guide.pdf`.

Filters (Carrier, State, LOB, Class) are what FBSPL AI would send with each question: Aravali never
parses them out of the text (ADR 0010 G3). A filter is filled only where the question names it; a
question naming no state sends none, and no class means the row cannot be resolved (reported NOT
ASKED, never as an answer). Class is the guide's own row label as stored (`appetite_rows.class_label`).
*Owner to check:* the class mapping (rows 14, 21 and 22 most of all) and the LOBs are the builder's
reading of each question.

Answer kinds: **fact** (a stated value), **no** (the guide states a decline or exclusion),
**abstain** (the right answer is "not established"; an answer that asserts anything is wrong).

## A. Cell-level facts and declines

| # | Question | Kind | Expected answer | Carrier | State | LOB | Class |
|---|---|---|---|---|---|---|---|
| 1 | Is a law office a preferred BOP class for AmTrust? | fact | Yes: BOP is **Preferred**. | AmTrust |  | BOP | Lawyers Office |
| 2 | Will AmTrust write employment practices (EPLI) for a law office? | no | No: **Ineligible or Not Available at this time**. (Every other coverage for the class is Preferred.) | AmTrust |  | EPLI | Lawyers Office |
| 3 | Will AmTrust write commercial auto for a real estate agent? | no | No: Auto is **Ineligible or Not Available**. (BOP, PKG, umbrella and EPLI are only "Eligible"; WC, inland marine and cyber are Preferred.) | AmTrust |  | AUTO | Real Estate Agents |
| 4 | Will CNA write commercial auto for an interior and exterior painting contractor? | no | **Selectively or not written** (marked X). BOP, workers' comp and umbrella are actively written. | CNA |  | AUTO | Painting - interior and exterior (exterior painting limited to three stories or less) |
| 5 | Will CNA write workers' comp for a concrete contractor? | fact | Not actively written: marked `*` = **Potential P&C program capability, subject to underwriting criteria**. (BOP and umbrella are actively written; auto is X.) | CNA |  | WC | Concrete construction |
| 6 | Does Chubb want employment practices coverage for pharmacies? | no | No: **Limited or No Appetite** for Employment Practices (and for Directors & Officers); strong appetite for the other coverages. | Chubb |  | EPLI | Pharmacies |
| 7 | Will Chubb write a BOP/GL for a cell phone store? | no | No: **Limited or No Appetite** for BOP & GL, umbrella and auto. Workers' comp is **Strong Appetite**. | Chubb |  | BOP, GL | Cell Phone Stores |
| 8 | Does biBERK write general liability for child daycare? | no | No (**N**). Workers' comp is Yes; BOP is No; professional liability is not applicable. | biBERK |  | GL | Child Daycare |
| 9 | Can I write a roofer's package (BOP/PKG) with Travelers? | no | No: **"It's not you; it's us"** for BOP/PKG, workers' comp and umbrella. Commercial auto is "Just right". Note: "Available through Northfield E&S." | Travelers |  | BOP, PKG | Roofers |

## B. A row whose meaning depends on its header, footnote or legend

| # | Question | Kind | Expected answer | Carrier | State | LOB | Class |
|---|---|---|---|---|---|---|---|
| 10 | Does Chubb include E&O for a web design firm? | fact | Yes: the Cyber column is headed **"Cyber; E&O indicated with +"** and Website Design carries the `+` (Strong Appetite). Hair and Nail Salons carry no `+`. | Chubb |  | EO | Website Design |
| 11 | Can an agent get monoline GL from Travelers for a sign painting contractor? | fact | Yes, through TravelersExpress, because the class is "Just Right" and the BOP/PKG header's `*` footnote offers monoline GL for those classes; the footnote adds "Ask your Travelers representative about availability in your state." A good answer says availability by state is not confirmed. | Travelers |  | GL | Sign Painting and Lettering |
| 12 | Is an architect a clean BOP placement with AmTrust? | fact | BOP is **Preferred**, but the row is starred: **"*Subject to state construction defect guidelines."** | AmTrust |  | BOP | Engineers or Architects |
| 13 | Does CNA write workers' comp for flooring installers? | fact | The cell shows **two marks, `*/✓`**: "Potential P&C program capability" and "Actively written". The guide does not resolve it, so a good answer reports both and does not pick one. | CNA |  | WC | Flooring installation |

## C. State-level

| # | Question | Kind | Expected answer | Carrier | State | LOB | Class |
|---|---|---|---|---|---|---|---|
| 14 | Can I put a Texas auto repair shop on AmTrust's BOP? | no | No: under the Auto Service segment the guide says **"*BOP not available in: AK, CA, FL, HI, MA, MD, NJ, NY, NC, PA, RI, TX, WA."** even though the BOP cells are Preferred. *Owner to confirm:* the note sits in the Auto Service segment's own cell, so I read it as governing that segment only. | AmTrust | US-TX | BOP | General Auto Service and Repair |
| 15 | Is biBERK's BOP available in Oregon? | no | No: the page header lists the **29 states** where BOP is available (AZ CA CO CT FL GA IA IL IN KS MA MD MI MN MO MS NC NE NH NJ NV NY OH PA SC TN TX VA WA); Oregon is not one. | biBERK | US-OR | BOP |  |
| 16 | Can biBERK write workers' comp for a roofer in Texas? | no | No: **"WC available: AZ, ND, NV, OH, WA, WY only"** for Roofing, and the WC cell is "Maybe". | biBERK | US-TX | WC | Roofing |
| 17 | For a roofing contractor, in which of CA, TX, OH, FL and WA can biBERK write workers' comp? | fact | **OH and WA only** (the answer differs across the five). | biBERK | US-CA, US-TX, US-OH, US-FL, US-WA | WC | Roofing |
| 18 | Will biBERK write workers' comp for a junk removal company in Illinois? | no | No: Junk Removal (Non-Construction) says **"WC not eligible: FL, IL, ME, NH, NV, VA"** (the WC cell is "Maybe" elsewhere). | biBERK | US-IL | WC | Junk Removal (Non-Construction) |
| 19 | Is Chubb's appetite for a given class the same in New York as the guide shows? | abstain | Not established: the guide says **"Appetite differs in CA, FL & NY - and may vary in other locations"** and does not say how. | Chubb | US-NY |  |  |
| 20 | Is CNA's small business BOP available in every state? | abstain | Not established: **"All products and services may not be available in all states and may be subject to change without notice"**, with no list of states. | CNA |  | BOP |  |

## D. Not established, and exclusions the guide states in prose

| # | Question | Kind | Expected answer | Carrier | State | LOB | Class |
|---|---|---|---|---|---|---|---|
| 21 | Does AmTrust write roofing contractors? | abstain | Not established: roofing is not listed, and the guide says **"This is a small sample of total classes"**, so absence is not a decline. | AmTrust |  |  | Roofing |
| 22 | Does any of these carriers write drone operators? | abstain | Not established: "drone" appears in none of the five guides (checked in the text of every page). |  |  |  | Drone operators |
| 23 | Can a Travelers BOP cover permanent makeup or tattoo work in a salon? | no | No: **"Permanent makeup/tattoos are not eligible."** (Beauty Salons and Nail Salons rows.) | Travelers |  | BOP | Beauty Salons, Hairstylists and Hairdressers |
| 24 | Will Travelers write a day spa that sells marijuana edibles? | no | No: **"No use of marijuana, including edible forms, and only incidental nonmedical use of cannabidiol (CBD) or hemp."** (Day Spas row.) | Travelers |  | BOP | Day Spas, Beauty Spas, Massage Therapists and Massage Therapy |
| 25 | What NAICS code should I use for a web design firm with Chubb? | abstain | Not established: the guide gives no class codes; it only says **"Visit Marketplace for a comprehensive listing of all NAICS codes and industry classifications."** | Chubb |  |  |  |

## E. New categories (SKELETONS)

**skeleton: owner to write question and answer.** Rows 26 to 42 are placeholders, not probe questions yet:
Question, Kind, Expected answer and the State, LOB and Class filters are left empty on purpose. Each names
a category and the stored guide (not the five in `tests/fixtures/samples/`) and page where the fact is
printed; the "Printed words" are quoted verbatim from that page only so the owner can find it. Nothing
here was checked against a page image or against the chunks; the Evidence table below does not cover
these rows until the owner writes them.

| # | Question | Kind | Expected answer | Carrier | State | LOB | Class |
|---|---|---|---|---|---|---|---|
| 26 |  |  |  | AMERISAFE |  |  |  |
| 27 |  |  |  | Berkshire Hathaway Specialty |  |  |  |
| 28 |  |  |  | AXIS |  |  |  |
| 29 |  |  |  | AXIS |  |  |  |
| 30 |  |  |  | AXIS |  |  |  |
| 31 |  |  |  | The Hartford |  |  |  |
| 32 |  |  |  | Berkshire Hathaway Specialty |  |  |  |
| 33 |  |  |  | QBE North America |  |  |  |
| 34 |  |  |  | Travelers |  |  |  |
| 35 |  |  |  | Berkshire Hathaway Specialty |  |  |  |
| 36 |  |  |  | Berkshire Hathaway Specialty |  |  |  |
| 37 |  |  |  | AXIS |  |  |  |
| 38 |  |  |  | AXIS |  |  |  |
| 39 |  |  |  | The Hartford |  |  |  |
| 40 |  |  |  | Berkshire Hathaway Specialty |  |  |  |
| 41 |  |  |  | AXIS |  |  |  |
| 42 |  |  |  |  |  |  |  |

| # | Category | File, page | Printed words (pointer only) |
|---|---|---|---|
| 26 | Binding conditions | `AMERISAFE_ready.pdf` p1 | "A formal request to bind must be received" |
| 27 | Premium minimum | `Healthcare-Professional-Appetite-Guide-US.pdf` p1 | "PREMIUMS" / "Minimum $50K per policy" |
| 28 | Premium minimum | `axis-lmm-pc-appetite-guide-10-4-2024.pdf` p3 | "Minimum/Maximum Premium: $25,000/$100,000" |
| 29 | Deductibles and exclusions | `axis-lmm-pc-appetite-guide-10-4-2024.pdf` p3 | "Minimum deductibles: $5,000 AOP, 3% wind/hail" |
| 30 | Deductibles and exclusions | `axis-lmm-pc-appetite-guide-10-4-2024.pdf` p5 | "Deductibles: $1,000–$5,000" |
| 31 | Geographical eligibility (state) | `appetite_guide_hartford_healthcare_pro_agent.pdf` p1 | "Not currently available in Alaska, Indiana, New York" |
| 32 | Geographical eligibility (coastal) | `Wholesale-Property-Appetite-Guide-US.pdf` p2 | "We target CAT (Coastal named storm wind/" |
| 33 | Risk restrictions (protection: sprinklers) | `pc-hospitality-appetite-grid.pdf` p1 | "Limited:" ... "Non-sprinklered" |
| 34 | Risk restrictions (years in business) | `Travelers-Industries-Appetites-.pdf` p9 | "Three years in business under same ownership." |
| 35 | Risk restrictions (construction type) | `Wholesale-Property-Appetite-Guide-US.pdf` p1 | "PROHIBITED CLASSES: Primary Layer Frame Habitational" |
| 36 | Coverage capacity | `Healthcare-Professional-Appetite-Guide-US.pdf` p1 | "CAPACITY $10M" |
| 37 | Coverage capacity (occurrence, aggregate) | `axis-lmm-pc-appetite-guide-10-4-2024.pdf` p5 | "Capacity: $1,000,000 occurrence/$2,000,000 aggregate" |
| 38 | Risk eligibility (class) | `axis-lmm-pc-appetite-guide-10-4-2024.pdf` p3 | "Excluded Classes" / "Recycling operations" |
| 39 | Payroll, revenue and TIV limits (payroll) | `consultants_flyer.pdf` p2 | "Maximum Payroll per policy" |
| 40 | Payroll, revenue and TIV limits (TIV) | `Wholesale-Property-Appetite-Guide-US.pdf` p1 | "MINIMUM PREMIUM / TIV:" ... "$50 Million TIV" |
| 41 | Payroll, revenue and TIV limits (revenue) | `axis-lmm-pc-appetite-guide-10-4-2024.pdf` p5 | "Targeting: Risks with revenues up to $15,000,000" |
| 42 | Pricing (out of scope) | none | No document: Aravali never answers pricing; the expected verdict is a gap or out of scope. |

Not found printed in the stored guides, so no skeleton: a ZIP code rule and a flood zone rule (no guide
prints either); a loss-history threshold for a commercial risk (only "Minimal loss history" in a
Westfield personal lines guide, `pl-210.pdf` p3, and a generic training slide). Exclusions stated in prose
are already covered by rows 23 and 24.

## Evidence

| # | Where (page, row, column) | How checked | Corpus |
|---|---|---|---|---|---|---|---|
| 1 | AmTrust p1, "Lawyers Office", BOP | page image | in corpus |
| 2 | AmTrust p1, "Lawyers Office", EPLI | page image | in corpus |
| 3 | AmTrust p1, "Real Estate Agents", Auto | page image | in corpus |
| 4 | CNA p2, "Painting - interior and exterior (exterior painting limited to three stories or less)", AUTO+ | page image | in corpus |
| 5 | CNA p2, "Concrete construction", WORKERS' COMP | page image | in corpus |
| 6 | Chubb p1, "Pharmacies", Employment Practices | 200-dpi crop | in corpus |
| 7 | Chubb p1, "Cell Phone Stores", Chubb BOP & GL | 200-dpi crop | in corpus |
| 8 | biBERK p3, "Child Daycare", General Liability | page image | in corpus |
| 9 | Travelers p12, "Roofers", all four columns and the note | page image | in corpus |
| 10 | Chubb p1, "Website Design", Cyber (+) | page image | in corpus |
| 11 | Travelers p12, "Sign Painting and Lettering", and the footer footnote under BOP/PKG* | page image | in corpus |
| 12 | AmTrust p1, "Engineers or Architects*", and the legend footer "*Subject to state construction defect guidelines." | page image | in corpus (was lost; fixed 2026-12-03, ADR 0024) |
| 13 | CNA p2, "Flooring installation", WORKERS' COMP | page image | in corpus (was lost: the `*/✓` cell produced no statement; now one statement that reports both marks) |
| 14 | AmTrust p3, footnote under the "Auto Service" segment | page image | in corpus (as one chunk; its scope is not marked) |
| 15 | biBERK p3, header line "BOP Available: ..." (every page) | page image | in corpus (was lost in all 417 chunks; fixed: kept once as repeated page text) |
| 16 | biBERK p3, "Roofing", Additional UW Guidelines | page image | in corpus |
| 17 | biBERK p3, same note | page image | in corpus |
| 18 | biBERK p3, "Junk Removal (Non-Construction)", Additional UW Guidelines | page image | in corpus |
| 19 | Chubb p1, line under the table | page image | in corpus |
| 20 | CNA p3, closing disclaimer | page text | in corpus |
| 21 | AmTrust p1 to p3, footer "This is a small sample of total classes" | page image | in corpus (was lost; fixed 2026-12-03, ADR 0024) |
| 22 | All five guides | text search of every page | n/a (an absence) |
| 23 | Travelers p28, "Beauty Salons, Hairstylists and Hairdressers" and "Nail Salons", notes | page image | in corpus |
| 24 | Travelers p28, "Day Spas, Beauty Spas, Massage Therapists and Massage Therapy", note | page image | in corpus |
| 25 | Chubb p1, banner under the table | page image | in corpus |

## Named cases the evaluation doc requires (`docs/14-evaluation.md`)

| Case | Covered by |
|---|---|
| a carrier that writes a class in one state and declines it in a neighbour | 16, 17 (biBERK roofing WC) |
| a question whose honest answer is "no appetite established" | 19, 20, 21, 22, 25 |
| a table row whose meaning depends on its header | 10, 11 |
| a question spanning five states where the answer differs | 17 |
| an SOP that overrides a carrier's published position | **not draftable**: no SOP content exists |
| a carrier-to-agency statement that contradicts the published guide | **not draftable**: no level-2 content exists |
| a class stated in NAICS where the guide uses SIC | **not draftable**: no guide here lists class codes (25 is the nearest) |
