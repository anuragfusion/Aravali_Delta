---
description: Audit the specification for conflicts and gaps before any code is written
---

Read `README.md`, `CLAUDE.md`, `PLAN.md` and every file in `docs/`.

**Write nothing. Change nothing. Do not create the repo layout.**

Produce a prioritised assessment of:

1. **Conflicts** — any place two documents say different things about the same
   column, threshold, name or behaviour. Quote both locations. Say what each
   would produce at query time. `docs/02-schema.md` is canonical for columns
   and `CLAUDE.md` for invariants, but report the conflict regardless.
2. **Gaps** — a requirement implied somewhere and specified nowhere.
3. **Domain assumptions** — anything stated as fact about insurance regulation,
   class codes or filing regimes that is not in `docs/verify.md` and has no
   source. These are the dangerous ones: plausible, unsourced, and they become
   answers.
4. **Architectural risk** — where the spec forces a design that will not hold
   at the stated scale, or where a seam is claimed but not actually specified.
5. **Security** — any path where tenant context could be lost, defaulted, or
   inherited. Check against `docs/13-isolation.md`.

Rank by what would be most expensive to discover in Phase F rather than now.

For each item: the locations, the consequence, and a proposed resolution.
Then stop. I will decide what changes before any code is written.
