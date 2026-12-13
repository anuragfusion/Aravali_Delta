"""The task list. docs/10-llm-gateway.md owns it; this enum mirrors it and nothing else may add to it.

There is no `answer` and no `summarise` task: Aravali never produces an answer.
"""

from enum import StrEnum


class Task(StrEnum):
    EMBED = "embed"
    RERANK = "rerank"
    EXTRACT = "extract"
    CLASSIFY = "classify"
    STRUCTURE = "structure"  # ADR 0056: one model, no fallback
