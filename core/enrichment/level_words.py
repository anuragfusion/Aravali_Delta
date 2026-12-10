"""What a heading's words mean, as DATA a person fills from the guides (owner plan 2026-12-10).

The code has the table's shape and nothing of its content: `seeds/level_words.csv` is `word,level`, one
row per printed word, and an empty file is a valid table that maps nothing. A model never gives a
level (its reply has no field for one); a level comes from, in this order, the document's own legend,
then this table, then nothing. A word in neither is `unknown` with a review reason: a level is never
guessed (invariant 17: what no source says is not read as any answer).
"""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from core.enrichment.wording import norm

SEED = Path(__file__).resolve().parents[2] / "seeds" / "level_words.csv"
LEVELS = frozenset({"target", "acceptable", "restricted", "declined", "not_applicable", "unknown"})
UNMAPPED = (
    "unmapped_legend_token"  # also for a section with no heading and no legend: no word at all
)


@dataclass(frozen=True)
class LevelChoice:
    level: str
    review_reason: str | None
    source: Literal["legend", "table", "none"]


def load_level_words(path: Path = SEED) -> dict[str, str]:
    """normalised word -> level. A blank word, an unknown level, or one word given two levels is an
    error, never a pick: the table is a person's statement and a contradiction in it is theirs to fix."""
    table: dict[str, str] = {}
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            word, level = norm(row["word"] or ""), (row["level"] or "").strip()
            if not word:
                raise ValueError(f"{path.name}: a blank word")
            if level not in LEVELS:
                raise ValueError(
                    f"{path.name}: {word!r} has level {level!r}, not one of {sorted(LEVELS)}"
                )
            if table.setdefault(word, level) != level:
                raise ValueError(f"{path.name}: {word!r} is given two levels (listed twice)")
    return table


def level_for_word(word: str | None, table: dict[str, str]) -> str | None:
    return table.get(norm(word)) if word else None


def resolve_level(legend_level: str | None, word: str | None, table: dict[str, str]) -> LevelChoice:
    """The document's own legend first, then the table, else unknown and for review."""
    if legend_level:
        return LevelChoice(legend_level, None, "legend")
    found = level_for_word(word, table)
    if found:
        return LevelChoice(found, None, "table")
    return LevelChoice("unknown", UNMAPPED, "none")
