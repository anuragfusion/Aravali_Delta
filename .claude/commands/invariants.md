---
description: Audit the working tree against the invariants in CLAUDE.md
allowed-tools: Read, Grep, Glob, Bash(rg:*), Bash(git diff:*)
---

Audit the current working tree against the fifteen invariants in `CLAUDE.md`.

For each one, do not reason from memory — find evidence in the code. Useful
checks:

- Provider SDK imports outside `core/llm/`: search for `boto3`, `anthropic`,
  `openai`, `google.genai`.
- Hardcoded model strings outside `settings.py`.
- SQL outside `core/db/`.
- Any path that writes `tenant_id = 'GLOBAL'` reachable from `api/`.
- Jurisdiction expansion that can produce a full state list from an unknown
  mode.
- Any delete of a `chunk_ledger` row that is not behind the two-crawl rule.
- Cache keys built from embeddings without the resolved filters.
- `EXCLUDES` edges with `status='curated'` set by anything but a human review
  path.

Report a table: invariant, status (holds / violated / cannot tell), and the
file and line that proves it. Do not fix anything. End with the single most
serious finding and why it is silent in production.
