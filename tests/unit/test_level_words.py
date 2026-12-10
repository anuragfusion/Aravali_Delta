"""What a printed word means, as DATA (owner plan 2026-12-10, Day 2). ONE table, `carrier` nullable:
a carrier row is that carrier's own word (ADR 0027), a NULL row is a general word. Precedence is the
document's legend, the carrier's row, the general row, then `unknown` with a review reason: a level is
never guessed. The table's rows are a person's; nothing here invents one. Abstract words only."""

from pathlib import Path

import pytest

from core.enrichment.level_words import (
    NO_HEADING,
    SEED,
    UNMAPPED,
    LevelRow,
    level_for_word,
    load_level_words,
    resolve_level,
)
from core.enrichment.wording import LEVELS, norm

pytestmark = pytest.mark.unit
TABLE = {
    (None, "word one"): LevelRow("target", 0.9, None),
    (None, "word two"): LevelRow("declined", 0.9, "a page"),
    ("carrier-a", "word one"): LevelRow("restricted", 0.5, "ADR 0027"),
}


def test_the_carriers_own_row_beats_the_general_row_and_the_general_row_is_the_fallback() -> None:
    assert level_for_word("Carrier-A", "Word  ONE*", TABLE) == LevelRow(
        "restricted", 0.5, "ADR 0027"
    )
    assert level_for_word("carrier-b", "word one", TABLE) == LevelRow("target", 0.9, None)
    assert level_for_word(None, "word one", TABLE) == LevelRow("target", 0.9, None)
    assert level_for_word("carrier-a", "word two", TABLE).level == "declined"  # type: ignore[union-attr]
    assert level_for_word("carrier-a", "word three", TABLE) is None
    assert level_for_word("carrier-a", None, TABLE) is None


def test_the_documents_own_legend_wins_over_every_row() -> None:
    c = resolve_level("acceptable", "carrier-a", "word one", TABLE)
    assert (c.level, c.confidence, c.review_reason, c.source) == (
        "acceptable",
        None,
        None,
        "legend",
    )


def test_without_a_legend_the_carrier_row_then_the_general_row_decides() -> None:
    a = resolve_level(None, "carrier-a", "word one", TABLE)
    assert (a.level, a.confidence, a.source, a.review_reason) == (
        "restricted",
        0.5,
        "carrier",
        None,
    )
    g = resolve_level(None, "carrier-b", "word one", TABLE)
    assert (g.level, g.confidence, g.source) == ("target", 0.9, "general")


@pytest.mark.parametrize(
    ("word", "reason"),
    [("Word Three", UNMAPPED), ("Preferred", UNMAPPED), (None, NO_HEADING), ("", NO_HEADING)],
)
def test_a_word_in_no_row_is_unknown_with_its_reason_and_never_guessed(
    word: str | None, reason: str
) -> None:
    for table in (TABLE, {}):  # an empty table guesses nothing either
        c = resolve_level(None, "carrier-a", word, table)
        assert (c.level, c.review_reason, c.source) == ("unknown", reason, "none")


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "t.csv"
    p.write_text("carrier,word,level,confidence,evidence\n" + body)
    return p


def test_a_header_only_file_is_an_empty_table_and_evidence_may_be_blank(tmp_path: Path) -> None:
    assert load_level_words(_write(tmp_path, "")) == {}
    t = load_level_words(_write(tmp_path, ",Word One*,target,0.8,\n"))
    assert t == {(None, "word one"): LevelRow("target", 0.8, None)}


def test_a_table_that_contradicts_itself_or_is_malformed_is_refused(tmp_path: Path) -> None:
    for body, why in (
        ("a,word one,target,0.9,x\nA,Word  One,declined,0.9,x\n", "two different"),
        (",word one,wanted,0.9,x\n", "level"),
        (",  ,target,0.9,x\n", "blank"),
        (",word one,target,,x\n", "confidence"),
        (",word one,target,1.5,x\n", "confidence"),
        (",word one,target,high,x\n", "confidence"),
    ):
        with pytest.raises(ValueError, match=why):
            load_level_words(_write(tmp_path, body))
    same = load_level_words(_write(tmp_path, "a,word one,target,0.9,x\nA,Word  One,target,0.9,x\n"))
    assert len(same) == 1


def test_every_row_of_the_old_wording_table_is_in_the_seed_unchanged() -> None:
    """The equivalence that makes the later switch safe: for every (carrier, label) of
    `wording.LEVELS`, the seed gives the same level and the same confidence, and those rows say where
    they came from. A row that is not from ADR 0027 is a person's and is not checked here."""
    table = load_level_words(SEED)
    for carrier, labels in LEVELS.items():
        for label, (level, confidence) in labels.items():
            row = table[(norm(carrier), norm(label))]
            assert (row.level, row.confidence, row.evidence) == (level, confidence, "ADR 0027")
    old = {(norm(c), norm(w)) for c, labels in LEVELS.items() for w in labels}
    assert {
        k for k, r in table.items() if r.evidence == "ADR 0027"
    } == old  # nothing added under its name
