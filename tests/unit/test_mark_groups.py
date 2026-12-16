"""Mark groups (ADR 0058 option 1): the group key of a measured mark, and one confirm entry per group.

Fictitious labels and colours only; no carrier content.
"""

import pytest

from core.chunking.signature import Signature
from core.chunking.vision import norm
from core.enrichment.confirmed_levels import LEVEL_KINDS
from core.enrichment.grid_rows import CellMeaning
from core.enrichment.mark_groups import KIND, mark_entries, mark_key

pytestmark = pytest.mark.unit


def test_a_glyph_group_is_its_code_points_and_colour_and_survives_norm() -> None:
    dot, tick = (
        mark_key(Signature("•", "aa0000", None), 0.1),
        mark_key(Signature("✓", "aa0000", None), 0.1),
    )
    assert dot == "mark glyph u2022 aa0000" and tick == "mark glyph u2713 aa0000"
    assert norm(dot or "") == dot and norm(dot or "") != norm(tick or "")


def test_a_drawn_group_is_its_colour_and_ink_step() -> None:
    assert mark_key(Signature(None, "00aa00", 0.62), 0.1) == "mark drawn 00aa00 ink 6"
    assert (
        mark_key(Signature(None, "00aa00", 0.65), 0.1) == "mark drawn 00aa00 ink 7"
    )  # half rounds up
    assert mark_key(Signature(None, "00aa00", 0.62), None) is None  # no step: fail closed


def _cell(label: str, wording: str | None, header: str = "Column A") -> CellMeaning:
    return CellMeaning(label, header, wording, "ok", False, ())


def test_one_entry_per_group_on_the_page_it_is_first_seen_with_its_examples() -> None:
    g, r = "mark glyph u2022 00aa00", "mark glyph u2022 aa0000"
    cells = {
        3: [_cell("Row three", g)],
        1: [_cell("Row one", g), _cell("Row two", r), _cell("Row x", "Yes")],
    }
    got = {e.wording: e for e in mark_entries(cells)}
    assert set(got) == {g, r}  # a text-key wording ("Yes") is not a mark group
    assert got[g].kind == KIND and got[g].page == 1 and got[g].mark is None
    assert (
        got[g].evidence
        == "2 cells; e.g. p1 'Row one' under 'Column A'; p3 'Row three' under 'Column A'"
    )
    assert got[r].evidence == "1 cells; e.g. p1 'Row two' under 'Column A'"


def test_a_confirmed_mark_group_gives_a_level_like_a_legend_entry() -> None:
    assert KIND in LEVEL_KINDS
