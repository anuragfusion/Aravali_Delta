# Vision reader recall: the 2026-12-04 model bake-off

Status: measured, small sample. Not the Phase F recall number (see "What this is not").

## What was measured

Eight Bedrock models, each given the same 12 page images from 7 real guides, three times
(288 calls, $1.44, `ops/model_bakeoff.py`). The reader is the one in `core/chunking/vision.py` (ADR 0018):
the model reads labels and marks, and code drops anything not on the page. **Recall** here is the share of
the page's cells, as the deterministic chunker read them (1,530 cells), that a model's checked reading
reproduced with the same row, column and value. Pages were chosen where the chunker already reads many cells.

## Result

Strict score (exact row, column and value). Failed calls count as zero.

| Guide (pages read) | Cells | Kimi K2.5 | Haiku 4.5 | Qwen3-VL | Pixtral Large | Gemma 3 |
|---|---|---|---|---|---|---|
| AmTrust small (1, 2) | 264 | 36% | **100%** | 27% | 43% | 4% |
| Travelers (7, 10) | 116 | **82%** | 79% | 79% | 29% | 0% |
| CNA (2, 3) | 212 | 0% | 0% | 0% | 0% | 0% |
| Chubb 2024 (1) | 297 | **59%** | 0% | 29% | 32% | 0% |
| biBERK (1, 3) | 188 | 67% | **98%** | **98%** | 75% | 9% |
| AmTrust BOP (2, 4) | 210 | 46% | **51%** | **51%** | 38% | 3% |
| Chubb Access 2026 (1) | 243 | **57%** | 6% | 0% | 16% | 0% |
| **All 12 pages, mean of 3 reads** | 1,530 | **48%** | 43% | 35% | 33% | 2% |
| **Best of 3 reads, per page** | | **72%** | 49% | 56% | 49% | 5% |

Nemotron super, Nemotron nano and Nova Pro failed every call (text-only models, and an output limit
below ours). Taking the better of Kimi and Haiku on each page, across their six reads, reproduces 80%.

A second reader (Opus) re-scored by hand to allow a group prefix or an appended note in a row label and to
count 21 real Chubb Access cells the chunker had missed: Kimi 59%, Haiku 47%, Qwen 39%, Pixtral 35%
(and 68%, 55%, 45%, 41% leaving out CNA). That is the better estimate of what a model can read; the table
above is the one a script can reproduce.

## What the numbers say

- **No model is a safe single reader.** The best one per guide is different each time: Haiku on AmTrust
  small and biBERK, Kimi on Chubb, Travelers about equal. Haiku read only the marketing lists on the Chubb pages and skipped the table, in all three
  reads, and so did Qwen. A repeat does not catch that: Haiku's and Qwen's misses repeat, Kimi's errors are one-off slips.
- **CNA reads as zero for everyone.** Page 3 has no legend, so the models invent wording; a legend is
  needed to say what a mark means. This is the case the fallback exists for, and it fails.
- **Kimi's silent error is the dangerous one.** In about 145 statements it used a segment ("Professional
  Services") as the row, which widens one class's appetite to its whole segment. The label check cannot
  see it. The repeated-row-label check built after this report would have refused those tables (it fired on 7 of
  58 poor reads and 0 of 71 good ones).
- **Reading is not what is scored in production.** Code assigns the appetite level; the model only reads.
  A cell that is read right and mapped wrong is a different failure (ADR 0027).

## What this is not

- **Not recall@5.** That is retrieval (Phase E2). This is one reader against one reference.
- **Not an independent truth.** The reference is the chunker, so a cell it misses counts against a model that
  read it right (21 such cells found on one page), and a cell both get wrong counts as correct.
- **Not a general rate.** 12 pages, 7 PDFs, 5 carriers, 3 reads each, every page one the chunker
  already reads. The fallback is for the layouts it cannot read: Markel, EMC, QBE and Builders Mutual
  (`docs/verify.md`), which are not in this sample and have no reference at all.
- **Not the extraction pipeline's recall.** The chunker's own rows have no independent measure yet.

## To get a trustworthy number

A person reads a few pages from guides the chunker reads zero from, and writes the cells down. Score every
model there, where there is no chunker to flatter or penalise anyone. Until then, the safe choices are the
ones already made: the model only reads, code decides, a quarantined table is never an answer, and a second
reader's disagreement is a reason to review, not to publish.

Raw data: `calls.jsonl` in the run's scratch directory (288 lines); rerun with
`uv run python -m ops.model_bakeoff OUT --repeats 3`.
