"""Slanted type (ADR 0050, parser plan F6): LiteParse reports the slant of italic type as a rotation.
A run whose box is far flatter than a real turn by that angle could make it sits on a level line and
prose reads it; truly turned text stays out. In-memory words with neutral text and fictitious boxes."""

import math

import pytest

from core.chunking.checks import account_words
from core.models.blocks import BBox, Page, Word
from core.parsing.prose import is_level, prose_sections

pytestmark = pytest.mark.unit


def run(text: str, box: tuple[float, float, float, float], rotation: float = 0.0) -> Word:
    return Word(text, BBox(*box), rotation=rotation)


def turned(length: float, height: float, degrees: float) -> tuple[float, float]:
    """The box of a run `length` long and `height` tall, really turned by `degrees`."""
    r = math.radians(degrees)
    return length * math.cos(r) + height * math.sin(r), length * math.sin(r) + height * math.cos(r)


def test_horizontal_text_is_level() -> None:
    assert is_level(run("Plain words", (50, 100, 150, 112)))


def test_a_long_slanted_line_whose_box_is_one_line_tall_is_level() -> None:
    """Real: Berkshire's pollution guides set their opening paragraph in italics reported at 10
    degrees, each line's box 13 points tall and over 500 wide."""
    assert is_level(run("A line of italic type set across the page", (36, 172, 550, 185), rotation=10.0))  # fmt: skip


def test_text_really_turned_by_a_small_angle_is_not_level() -> None:
    w, h = turned(300.0, 12.0, 10.0)
    assert not is_level(run("Really turned words", (50, 100, 50 + w, 100 + h), rotation=10.0))


def test_steep_and_upside_down_text_is_not_level() -> None:
    assert not is_level(run("Diagonal header", (183, 150, 244, 213), rotation=-46.0))
    assert not is_level(run("Edge note", (20, 600, 30, 700), rotation=-90.0))
    assert not is_level(run("Upside down line", (32, 28, 241, 37), rotation=-180.0))


def test_a_slant_reported_as_a_full_turn_less_a_few_degrees_is_level() -> None:
    assert is_level(run("A line of italic type set across the page", (36, 172, 550, 185), rotation=350.0))  # fmt: skip


def test_a_short_slanted_word_cannot_be_told_from_a_turn_and_stays_out() -> None:
    assert not is_level(run("Note", (50, 100, 90, 113), rotation=10.0))


def test_prose_reads_a_slanted_line_in_its_place() -> None:
    words = [
        run("First plain line of the paragraph", (50, 100, 400, 110)),
        run("A slanted line of italic type in the middle", (50, 112, 450, 122), rotation=10.0),
        run("Last plain line of the paragraph", (50, 124, 400, 134)),
    ]
    [s] = prose_sections([Page(1, 600.0, 800.0, tuple(words), ())], {}, {})
    assert s.paras == (
        "First plain line of the paragraph A slanted line of italic type in the middle "
        "Last plain line of the paragraph",
    )


def test_a_level_slanted_run_in_no_chunk_is_unaccounted_and_a_turned_one_is_rotated() -> None:
    level = run("A slanted line of italic type in the middle", (50, 112, 450, 122), rotation=10.0)
    steep = run("Diagonal header", (183, 150, 244, 213), rotation=-46.0)
    [acc] = account_words((Page(1, 600.0, 800.0, (level, steep), ()),), (), (), {})
    assert (acc.unaccounted, acc.rotated) == (1, 1)
