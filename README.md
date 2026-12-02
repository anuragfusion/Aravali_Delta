# Aravali — specification repo

Carrier appetite intelligence for US and Canadian insurance agencies.
Multi-tenant retrieval over carrier appetite guides and agency SOPs, with
citations, conflict resolution and honest coverage gaps.

**This repo contains no application code.** It contains the specification and
the Claude Code configuration to build against it. Claude writes the code.

```
CLAUDE.md          the standing contract — invariants, code rules, conventions
                   section 3 is the repo layout Phase A creates
PLAN.md            phases A–H, each with its own tests and done criteria
docs/              the specification (00 domain → 14 evaluation)
                   02-schema.md is canonical for every column
docs/decisions/    ADRs 0001–0010
docs/verify.md     domain facts nobody has confirmed yet
.claude/
  settings.json    permissions and a report-only post-edit hook
  commands/        /audit /phase /invariants /probe /newtable /verify /review
  agents/          invariant-auditor, schema-guard, test-writer,
                   domain-checker, chunk-inspector
```

## Starting

```
claude
> /audit
```

`/audit` reads the whole specification and writes nothing. It reports
conflicts, gaps, unsourced domain assumptions and isolation risk, ranked by
what would be most expensive to find in Phase F. Fix what it finds, then:

```
> /phase A
```

`/phase` plans and waits. Nothing is written until you approve the plan.

## The order

| Phase | Builds |
|---|---|
| A | Foundation — compose, schema, migrations, settings, gateway, tracing |
| B | Delta engine — the four gates, the ledger, the safety rails |
| C | Parsing and chunking — tables, SOPs, structural paths |
| D | Enrichment — four tiers, jurisdiction modes, ontology seed |
| E | Retrieval — hybrid, scoping, fusion, rerank, cache |
| F | Resolution — authority, recency, gaps, eligibility, multi-state |
| G | API and isolation — `/v1/retrieve`, RLS, the isolation suite |
| H | Agency content — SOPs, tenant groups, submissions, training capture |

Do not start a phase before the one before it passes its tests. The order is
dependency order, not preference.

## The rules that matter most

1. Unknown jurisdiction is never all jurisdictions.
2. A single crawl never deletes a chunk.
3. Resolution is code, never a prompt.
4. Caches are keyed on resolved filters, never embedding similarity.
5. Tenant data never trains a shared model.

6. A NULL reference value is never read as false.
7. `tenant_id` comes from the JWT claim and is not in any request schema.

The full list is in `CLAUDE.md`. Breaking one is a bug even when the tests
pass.

A phase is done when three gates pass, not one: engineering (`make lint`,
`make test`, coverage), architecture (`/invariants`, the isolation suite), and
domain (probe cases, and every new assumption either sourced or in
`docs/verify.md`). See `docs/14-evaluation.md`.

## Status

Audited three times (see `docs/decisions/0009-audit-rulings.md` and
`0010-audit-3-rulings.md`). Remaining items are tracked there and in
`docs/verify.md`, and are to be settled in the phase that touches them.

The specification is **frozen** again as of ADR 0010. The remaining work is
Phase A, not more specification. If something is genuinely missing, it goes in
`docs/verify.md` or an ADR — not a new document.
