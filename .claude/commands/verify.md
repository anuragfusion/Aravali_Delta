---
description: Collect every unverified domain assumption into docs/verify.md
allowed-tools: Read, Grep, Glob, Edit, Bash(rg:*)
---

Find every `# VERIFY:` marker in the codebase and every place where a domain
fact is asserted without a source.

Look especially for: monopolistic workers' compensation states, states running
their own WC class systems, rate filing regimes, surplus lines requirements,
lines of authority names, NAICS-to-NCCI mappings, and any hardcoded
jurisdiction list.

Update `docs/verify.md` with a table: the claim, where it appears, what would
confirm or refute it, and whether anything currently depends on it being right.

Do not invent sources, and do not remove a marker because the value "looks
right". A wrong value in reference data propagates into every derived answer.
