# The domain

Producers place commercial risks with carriers. To do that they need to know
which carrier will write a given class, in a given state, for a business of a
given size and loss history. That knowledge lives in carrier appetite guides:
PDFs and web pages that change silently, differ by state, and contradict each
other.

Aravali holds that knowledge, keeps it current, and answers questions against
it with citations. FBSPL AI owns the model, the prompt and the interface.

## What makes it hard, in order of how often it bites

1. Carriers change appetite with no version number and no changelog.
2. Appetite is per state. Active in 48 and restricted in 2 is normal, and the
   2 are what matter.
3. The most valuable content is in tables, which naive chunking destroys.
4. "We write roofers" and "we do not write roofers" are near-identical to an
   embedding model.
5. An agency's own rules override the carrier's published appetite, and both
   have to be shown.
6. A confident wrong answer costs a submission, a relationship or an E&O
   claim. An honest "not established" costs nothing.

## Three content tiers

| Tier | Scope key | Contents | Role |
|---|---|---|---|
| 1 | `tenant_id='GLOBAL'` | Appetite guides, matrices, state exceptions | Shared knowledge |
| 2 | `tenant_id='agy_…'` | Agency SOPs, carrier-to-agency material | Private knowledge |
| 3 | `tenant_id` + `client_id` | Loss runs, policies, ACORDs | **Input, not corpus** |

Tier 3 never enters the semantic index. It is parsed into a
`submission_profiles` row that parameterises queries against tiers 1 and 2.

## Three levels of authority

| Level | What it is | Scope | Rank |
|---|---|---|---|
| 1 | Agency SOP — the agency's own commercial decision | tenant | 100 |
| 2 | Carrier-to-agency — the carrier told *this* agency | tenant | 50 |
| 3 | Carrier published — the public guide | GLOBAL | 10 |

Level 2 beats level 3 on the **underwriting fact**. Level 1 beats everything
on the **recommendation**. All applicable levels are returned with citations.

Level 2 is never auto-promoted to GLOBAL: a carrier email to one agency
routinely carries that agency's commission arrangement, negotiated limit or a
pilot offered to them alone.

## Entities

- **GLOBAL** is a reserved `tenant_id`, not a tenant. Everyone reads it; only
  the ingestion service role writes it.
- **Carrier** is three levels: group owns entity, entity owns program.
  Appetite attaches to the entity or the program, never the group. A carrier's
  US and Canadian companies are separate entities.
- **Tenant is the agency.** There is no separate `agency_id`; `tenants` is the
  agency record. One tenant per agency, never per state or per branch.
- **Tenant groups** exist for networks, clusters and holding companies.
  Sharing is explicit per content kind and **off by default**.
- **Client** belongs to one tenant and has submissions.

## Agency SOPs: seven kinds

| Kind | Behaviour at query time |
|---|---|
| `carrier_preference` | Overrides the recommendation; carrier still shown with the reason |
| `class_restriction` | Removes the class, SOP cited |
| `commission_rule` | Influences ranking, **and must be disclosed** |
| `binding_rule` | A warning keyed to the asking user |
| `submission_workflow` | A checklist beside the answer |
| `service_standard` | Context, not a filter |
| `compliance_rule` | A hard warning, never suppressed |

SOPs are chunked by rule, never by size.
