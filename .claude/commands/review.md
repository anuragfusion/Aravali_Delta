---
description: Review the current diff against this project's specific failure modes
allowed-tools: Read, Grep, Glob, Bash(git diff:*), Bash(git status)
---

Review the current diff. Generic lint findings are not useful here; look for
this project's failure modes:

- A jurisdiction that can be expanded from unknown.
- A chunk written with nulls where it should have been quarantined.
- A delete where there should be a supersede.
- Resolution logic drifting into a prompt.
- A cache key missing the resolved filters or `corpus_epoch`.
- A provider SDK or a model string outside its allowed home.
- An answer path that can return a carrier without licence and appointment
  status.
- A test that asserts behaviour the invariants forbid.

For each finding: the file and line, what breaks, and whether it fails loudly
or silently. Rank by whether it is silent. Do not fix anything.
