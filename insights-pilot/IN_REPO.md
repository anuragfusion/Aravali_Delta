# Why this folder is in the repo

Track B's code and prompts (owner, 2026-12-29; refreshed 2026-12-30 and 2026-12-31): the insights pilot (2026-12-18) and the
dynamic reader trial (`dynamic/`, 2026-12-21 to 2026-12-30), as they ran in a scratch folder outside the repo.
The reader's default is version 15 (`dynamic/paths.py`, owner 2026-12-31).

- Reference, not production code: nothing in core/, api/, worker/ or ops/ imports it. The reader moves
  into core/ later, under the repo's code rules.
- It does not meet those rules as it stands (several files exceed 400 lines; ruff is not applied). On this
  branch the folder is left out of ruff and the size check, provisionally: that is the owner's ruling.
- Here: the pilot's and the reader's Python code, the prompts (`dynamic/prompts/`, one file each; see its
  README) and the scratch LiteLLM proxy settings (`proxy/`, environment variable names only).
- Not here, kept on the owner's disk: notes and results, test questions and truth grids, the guide
  lists, the guide PDFs, cached model replies (runs*/), assembled outputs and vectors (out*/), the
  virtualenv and the scratch proxy key (`proxy/.key`). The code does not run from this folder alone.
- The after-merge accuracy test (2026-12-31): `after_merge/acc_context.py` records what Anurag's test
  assistant shows its answer writer on a stack built from track A's tip or this branch (it imports this
  repo's `core/` and `ops/` unchanged, and is run from that checkout); `dynamic/dyn_acc.py` answers, judges
  and reports those contexts on the pilot's yardstick. The results are kept on the owner's disk.
- `retrieve.py` reads the repo's question files from `ARAVALI_OPS`, or finds `ops/` beside or around
  this folder.
