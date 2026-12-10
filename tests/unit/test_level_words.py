"""A heading's level comes from a table a person fills from the guides, never from memory and never
from the model (owner plan 2026-12-10, Day 2). The code needs the table's SHAPE only. A word that is
not in it is `unknown` with a reason, never a guessed level. Abstract words only (CLAUDE.md s.8)."""

from pathlib import Path

import pytest

from core.enrichment.level_words import (
    SEED,
    UNMAPPED,
    level_for_word,
    load_level_words,
    resolve_level,
)

pytestmark = pytest.mark.unit
TABLE = {"word one": "target", "word two": "declined"}


def test_the_shipped_seed_loads_and_a_header_only_file_is_an_empty_table(tmp_path: Path) -> None:
    assert isinstance(load_level_words(SEED), dict)
    empty = tmp_path / "empty.csv"
    empty.write_text("word,level\n")
    assert load_level_words(empty) == {}


def test_a_word_is_looked_up_as_printed_case_spacing_and_stars_aside() -> None:
    assert level_for_word("  Word   ONE* ", TABLE) == "target"
    assert level_for_word("word three", TABLE) is None
    assert level_for_word(None, TABLE) is None


def test_the_documents_own_legend_wins_over_the_table() -> None:
    c = resolve_level("restricted", "Word One", TABLE)
    assert (c.level, c.review_reason, c.source) == ("restricted", None, "legend")


def test_with_no_legend_the_table_decides() -> None:
    c = resolve_level(None, "Word Two", TABLE)
    assert (c.level, c.review_reason, c.source) == ("declined", None, "table")


@pytest.mark.parametrize("word", ["Word Three", None, "", "Preferred"])
def test_a_word_not_in_the_table_is_unknown_with_its_reason_and_never_guessed(
    word: str | None,
) -> None:
    c = resolve_level(None, word, TABLE)
    assert (c.level, c.review_reason, c.source) == ("unknown", UNMAPPED, "none")
    assert resolve_level(None, word, {}).level == "unknown"  # an empty table guesses nothing either


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "t.csv"
    p.write_text("word,level\n" + body)
    return p


def test_a_table_that_contradicts_itself_or_names_no_such_level_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="twice"):
        load_level_words(_write(tmp_path, "word one,target\nWord  One,declined\n"))
    with pytest.raises(ValueError, match="level"):
        load_level_words(_write(tmp_path, "word one,wanted\n"))
    with pytest.raises(ValueError, match="blank"):
        load_level_words(_write(tmp_path, " ,target\n"))
    assert load_level_words(_write(tmp_path, "word one,target\nWord  One,target\n")) == {
        "word one": "target"
    }
