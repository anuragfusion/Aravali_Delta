"""The render check: what the page SHOWS beats what the vector data claims (ADR 0016)."""

from dataclasses import replace

import pytest

from core.chunking.document import analyse
from tests.unit.pdf_builders import BLUE, GREEN, RED, Spec, base_marks, doc, page, rendered, word

pytestmark = pytest.mark.unit


def run(spec: Spec, **shown):  # type: ignore[no-untyped-def]
    p = page(1, spec)
    return analyse(doc(p), {1: rendered(p, **shown)})


def spec(**over: object) -> Spec:
    return Spec(
        **(
            {
                "rows": ["Row 1", "Row 2", "Row 3", "Row 4"],
                "cols": ["Column A", "Column B", "Column C"],
                "marks": base_marks(),
            }
            | over
        )
    )  # type: ignore[arg-type]


def test_a_page_that_shows_what_the_vectors_claim_is_verified_quietly() -> None:
    a = run(spec())
    assert "render_override" not in a.report.codes("warn") and not a.report.codes("error")
    assert "render_checked" in a.report.codes("info")


def test_when_the_page_shows_another_legend_colour_the_page_wins_and_it_is_reported() -> None:
    """Chubb draws an image over some squares: the vector says green, a reader sees red."""
    a = run(spec(), overrides={(1, 2): RED})
    cell = next(s for s in a.statements[0][1] if (s.row, s.col) == (1, 2))
    assert cell.meaning == "Meaning two"  # red, as rendered
    assert "render_override" in a.report.codes("warn")
    msg = next(f.message for f in a.report.findings if f.code == "render_override")
    assert "Row 2" in msg and "Column C" in msg  # says which cell


def test_a_rendered_colour_that_is_not_in_the_legend_quarantines_the_table() -> None:
    a = run(spec(), overrides={(0, 0): "ff00ff"})
    assert "render_disagrees" in a.report.codes("error") and a.statements[0][1] == ()


def test_a_mark_that_is_covered_up_on_the_page_quarantines_the_table() -> None:
    a = run(spec(), overrides={(2, 1): None})  # painted white: nothing visible
    assert "render_disagrees" in a.report.codes("error")


def test_a_dark_symbol_on_a_mark_adds_the_legends_glyph_meaning_to_that_cell_only() -> None:
    a = run(spec(legend_glyph=True), dark={(0, 1)})
    stmts = {(s.row, s.col): s.text for s in a.statements[0][1]}
    assert "Extra meaning" in stmts[(0, 1)] and "Extra meaning" not in stmts[(0, 0)]
    assert "legend_glyph_unused" not in a.report.codes("warn")


def test_no_dark_symbol_means_no_glyph_and_the_unused_legend_entry_is_information() -> None:
    """With the page read too, an unused glyph most likely means there are none: info, not a warning."""
    a = run(spec(legend_glyph=True))
    assert "legend_glyph_unused" in a.report.codes("info")
    assert "legend_glyph_unused" not in a.report.codes("warn")


def test_two_glyphs_in_the_legend_are_never_guessed_between() -> None:
    p = page(1, spec(legend_glyph=True))
    gy = 150.0 + 30.0 * 4 + 40.0  # the legend strip
    two = replace(
        p,
        words=(
            *p.words,
            word("*", 610.0, gy - 2, 8.0, 14.0),
            word("Other meaning", 622.0, gy, 70.0),
        ),
    )
    a = analyse(doc(two), {1: rendered(two, dark={(0, 1)})})
    assert not any("Extra meaning" in s.text for s in a.statements[0][1])


def test_without_images_the_report_says_the_render_was_not_checked() -> None:
    a = analyse(doc(page(1, spec())))
    assert "render_unchecked" in a.report.codes("info")


def test_an_antialiased_edge_does_not_cause_an_override() -> None:
    a = run(spec(), overrides={(0, 0): "40ac48"})  # one shade off the legend green
    assert "render_override" not in a.report.codes("warn") and not a.report.codes("error")


def test_blue_stays_blue() -> None:
    a = run(spec(marks={(r, c): BLUE for r in range(4) for c in range(3)}))
    assert {s.meaning for s in a.statements[0][1]} == {"Meaning three"} and GREEN != BLUE
