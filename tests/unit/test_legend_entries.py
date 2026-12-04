"""From a document's legends to what `can_express_decline` needs (ADR 0028 decision 2). Legends here
are in-memory with obviously fictitious boxes; the labels are the carriers' own words from ADR 0027."""

import pytest

from core.enrichment.decline import can_express_decline, legend_entries
from core.models.appetite import LegendEntry as Rated
from core.models.blocks import BBox
from core.models.tables import Legend, LegendEntry, Matrix

pytestmark = pytest.mark.unit
BOX = BBox(0, 0, 1, 1)


def matrix(
    labels: list[str], glyphs: tuple[tuple[str, str], ...] = (), legend: bool = True
) -> Matrix:
    entries = tuple(LegendEntry("00ff00", label, BOX) for label in labels)
    return Matrix(
        page=1, caption="", columns=(), rows=(), cells=(),
        legend=Legend(1, entries, glyphs) if legend else None,
        legend_page=1 if legend else None, footnotes=(), box=BOX, accounted=(),
    )  # fmt: skip


def test_a_ratings_label_becomes_a_rating_with_the_level_the_wording_table_gives() -> None:
    got = legend_entries(
        [matrix(["Preferred", "Ineligible or Not Available at this time"])], "AmTrust"
    )
    assert got == [Rated("rating", "target"), Rated("rating", "declined")]


def test_a_glyph_is_a_modifier_with_no_level() -> None:
    got = legend_entries([matrix(["Strong Appetite"], glyphs=(("+", "Indicates E&O"),))], "Chubb")
    assert Rated("modifier", None) in got and Rated("rating", "target") in got


def test_a_label_the_table_does_not_know_is_unmapped() -> None:
    assert legend_entries([matrix(["Brand New Word"])], "AmTrust") == [Rated("rating", None)]
    assert legend_entries([matrix(["Preferred"])], "Carrier Nobody Mapped") == [
        Rated("rating", None)
    ]


def test_a_table_with_no_legend_leaves_the_question_open_never_false() -> None:
    """The matrix was read without a legend (it is quarantined): a legend may exist unread."""
    assert can_express_decline(legend_entries([matrix([], legend=False)], "AmTrust")) is None


def test_no_tables_at_all_is_a_document_that_cannot_decline() -> None:
    """The Hartford class lists: they say what is written, never what is refused."""
    assert can_express_decline(legend_entries([], "Hartford")) is False


def test_a_legend_with_a_declined_word_can_decline_and_one_without_cannot() -> None:
    can = [matrix(["Preferred", "Eligible", "Ineligible or Not Available at this time"])]
    assert can_express_decline(legend_entries(can, "AmTrust")) is True
    cannot = [matrix(["Preferred", "Eligible"])]
    assert can_express_decline(legend_entries(cannot, "AmTrust")) is False
