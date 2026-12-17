"""What a printed wording means: the level table and how one level is chosen (ADR 0054, ADR 0056 layer B).

The table holds only what a named person confirmed on THIS document (`confirmed_levels.level_table`),
keyed by the wording as printed, normalised. There is no carrier key and no seed: the carrier tables
that used to live in `wording.py` and `seeds/level_words.csv` are gone. A model never gives a level.
A level comes from, in this order:

  1. the document's own legend
  2. the table row for the wording
  3. nothing: `unknown`, with review reason `unmapped_legend_token` (or `no_heading` for no word)

A level is never guessed (invariant 17). `confidence` is how sure the mapping is (ADR 0027).
"""

from dataclasses import dataclass
from typing import Literal

LEVELS = frozenset({"target", "acceptable", "restricted", "declined", "not_applicable", "unknown"})
UNMAPPED = "unmapped_legend_token"  # a printed word that is in no row
NO_HEADING = "no_heading"  # no word at all: the level is not known, which is not "not a class"
UNKNOWN_CONFIDENCE = 0.9  # an `unknown` level is a statement that nothing is established


def norm(label: str) -> str:
    """Lower case, one space between words, no trailing star: how wordings are looked up."""
    return " ".join(label.replace("*", " ").lower().split())


@dataclass(frozen=True)
class LevelRow:
    level: str
    confidence: float
    evidence: str | None


LevelTable = dict[str, LevelRow]  # normalised wording -> row


@dataclass(frozen=True)
class LevelChoice:
    level: str
    confidence: float | None  # None: the document's own legend, or nothing established
    review_reason: str | None
    source: Literal["legend", "general", "none"]
    evidence: str | None = None  # the row's evidence (a confirmed entry's id, ADR 0054)


def resolve_level(legend_level: str | None, word: str | None, table: LevelTable) -> LevelChoice:
    """The document's own legend first, then the table row for the wording, else unknown."""
    if legend_level:
        return LevelChoice(legend_level, None, None, "legend")
    key = norm(word or "")
    row = table.get(key) if key else None
    if row is None:
        return LevelChoice("unknown", None, UNMAPPED if key else NO_HEADING, "none")
    return LevelChoice(row.level, row.confidence, None, "general", row.evidence)
