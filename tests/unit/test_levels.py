"""How one level is chosen (ADR 0054; moved from the retired test_level_words, ADR 0056 layer B).
The document's legend, then the confirmed row for the wording, then `unknown` with a review reason: a
level is never guessed. Abstract words only: nothing here is any carrier's wording."""

import pytest

from core.enrichment.levels import NO_HEADING, UNMAPPED, LevelRow, resolve_level

pytestmark = pytest.mark.unit
TABLE = {
    "word one": LevelRow("target", 0.9, None),
    "word two": LevelRow("declined", 0.9, "a page"),
}


def test_the_documents_own_legend_wins_over_every_row() -> None:
    c = resolve_level("acceptable", "word one", TABLE)
    assert (c.level, c.confidence, c.review_reason, c.source) == (
        "acceptable",
        None,
        None,
        "legend",
    )


def test_without_a_legend_the_row_for_the_wording_decides_as_printed_or_not() -> None:
    a = resolve_level(None, "Word  ONE*", TABLE)  # case, spacing and a star do not matter
    assert (a.level, a.confidence, a.source, a.review_reason) == ("target", 0.9, "general", None)
    assert resolve_level(None, "word two", TABLE).evidence == "a page"


@pytest.mark.parametrize(
    ("word", "reason"),
    [
        ("Word Three", UNMAPPED),
        ("Preferred", UNMAPPED),
        (None, NO_HEADING),
        ("", NO_HEADING),
        ("*", NO_HEADING),
    ],
)
def test_a_word_in_no_row_is_unknown_with_its_reason_and_never_guessed(
    word: str | None, reason: str
) -> None:
    for table in (TABLE, {}):  # an empty table guesses nothing either
        c = resolve_level(None, word, table)
        assert (c.level, c.review_reason, c.source) == ("unknown", reason, "none")
