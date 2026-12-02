---
description: Start a build phase from PLAN.md, plan first, then implement with its tests
argument-hint: "[A|B|C|D|E|F|G|H]"
---

Start phase **$ARGUMENTS** from `PLAN.md`.

Work in this order and do not skip ahead:

1. Read the phase section in `PLAN.md` and restate its goal in one sentence.
2. Confirm the previous phase's tests pass. If they do not, stop and say so.

   **Phase A has no previous phase.** For A, instead: check that the repo is
   empty of application code, that Docker and Python 3.12 are available, and
   that `docs/02-schema.md` and `docs/12-infrastructure.md` are present. Name
   anything missing, then go on to planning. Do not stop waiting for tests
   that cannot exist yet.
3. **Plan only.** List the files you will create or change, with one-line
   descriptions and the public function signatures. Estimate lines per file
   against the 400-line cap. Then stop and wait for me.
4. After I approve: write the tests named in the phase, then the code.
5. Run `make lint` and `make test`. Fix what fails.
6. Run the three gates in `docs/14-evaluation.md`: engineering, architecture,
   domain. A phase is not done until all three pass.
7. Report: files touched, tests added, which invariants from `CLAUDE.md` this
   phase touches, every assumption you made, and anything you added to
   `docs/verify.md`.

If anything in the phase conflicts with an invariant, say so instead of
implementing it.
