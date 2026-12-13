"""What a printed word means, as DATA a person owns (owner plan 2026-12-10, Day 2).

ONE table, `seeds/level_words.csv`: `carrier, word, level, confidence, evidence`. `carrier` is blank for
a general word and a carrier's name for that carrier's own wording. The code has the table's shape and
nothing of its content; an empty file is a valid table that maps nothing. A model never gives a level
(its reply has no field for one). A level comes from, in this order:

  1. the document's own legend
  2. the table row for this carrier
  3. the table row with no carrier
  4. nothing: `unknown` with review reason `unmapped_legend_token`

A level is never guessed (invariant 17: what no source says is not read as any answer). `confidence` is
how sure the mapping is, not how sure the carrier is (ADR 0027). `evidence` is where the row came from;
it may be blank for a new row, but a row moved from `wording.LEVELS` says `ADR 0027`.
"""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from core.enrichment.wording import norm

SEED = Path(__file__).resolve().parents[2] / "seeds" / "level_words.csv"
LEVELS = frozenset({"target", "acceptable", "restricted", "declined", "not_applicable", "unknown"})
UNMAPPED = "unmapped_legend_token"  # a printed word that is in no row
NO_HEADING = "no_heading"  # no word at all: the level is not known, which is not "not a class"
Key = tuple[str | None, str]  # (normalised carrier or None, normalised word)


@dataclass(frozen=True)
class LevelRow:
    level: str
    confidence: float
    evidence: str | None


@dataclass(frozen=True)
class LevelChoice:
    level: str
    confidence: float | None  # None: the document's own legend, or nothing established
    review_reason: str | None
    source: Literal["legend", "carrier", "general", "none"]
    evidence: str | None = None  # the table row's evidence (a confirmed entry's id, ADR 0054)


def _carrier(name: str | None) -> str | None:
    return (norm(name) or None) if name else None


def _row(path: Path, raw: dict[str, str]) -> tuple[Key, LevelRow]:
    word, carrier = norm(raw["word"] or ""), _carrier(raw["carrier"])
    level, evidence = (raw["level"] or "").strip(), (raw["evidence"] or "").strip() or None
    if not word:
        raise ValueError(f"{path.name}: a blank word")
    if level not in LEVELS:
        raise ValueError(f"{path.name}: {word!r} has level {level!r}, not one of {sorted(LEVELS)}")
    try:
        confidence = float(raw["confidence"])
    except (TypeError, ValueError):
        confidence = -1.0
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"{path.name}: {word!r} needs a confidence from 0 to 1")
    return (carrier, word), LevelRow(level, confidence, evidence)


def load_level_words(path: Path = SEED) -> dict[Key, LevelRow]:
    """A contradiction (one carrier and word given two rows that differ) is an error, never a pick:
    the table is a person's statement and a contradiction in it is theirs to fix."""
    table: dict[Key, LevelRow] = {}
    with path.open(newline="") as f:
        for raw in csv.DictReader(f):
            key, row = _row(path, raw)
            if table.setdefault(key, row) != row:
                raise ValueError(
                    f"{path.name}: {key[1]!r} is given two different rows for one carrier"
                )
    return table


def level_for_word(
    carrier: str | None, word: str | None, table: dict[Key, LevelRow]
) -> LevelRow | None:
    if not word or not norm(word):
        return None
    key = norm(word)
    return table.get((_carrier(carrier), key)) or table.get((None, key))


def resolve_level(
    legend_level: str | None, carrier: str | None, word: str | None, table: dict[Key, LevelRow]
) -> LevelChoice:
    """The document's own legend first, then this carrier's row, then the general row, else unknown."""
    if legend_level:
        return LevelChoice(legend_level, None, None, "legend")
    row = level_for_word(carrier, word, table)
    if row is None:
        return LevelChoice("unknown", None, UNMAPPED if word and norm(word) else NO_HEADING, "none")
    own = (_carrier(carrier), norm(word or "")) in table and carrier is not None
    return LevelChoice(
        row.level, row.confidence, None, "carrier" if own else "general", row.evidence
    )
