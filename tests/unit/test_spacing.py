"""Word gaps read from glyph advances (ADR 0042). Pure: glyphs are built in memory.

Each glyph's box is its advance box (pen position to pen position + advance), so the space between two
boxes is the offset the PDF put there. The Hartford set "Electrical Equipment Distributors" with letters
at -0.024 em and words at +0.103 em, and no space glyph; the parser ran it together.
"""

from core.chunking.spacing import respace
from core.models.blocks import BBox, Glyph

H = 10.0  # glyph height: em here is 10 points


def run(text: str, gaps: list[float], width: float = 5.0) -> list[Glyph]:
    """Glyphs for `text` (spaces included, as a PDF with space glyphs has them), each `width` wide,
    `gaps[i]` em between glyph i and i+1."""
    out: list[Glyph] = []
    x = 0.0
    for i, ch in enumerate(text):
        out.append(Glyph(ch, BBox(x, 0.0, x + width, H)))
        x += width + (gaps[i] if i < len(gaps) else 0.0) * H
    return out


def tracked(words: list[str], letter: float, word: float) -> tuple[str, list[Glyph]]:
    """Words set with no space glyph: `letter` em inside a word, `word` em between words."""
    joined = "".join(words)
    gaps: list[float] = []
    for i, w in enumerate(words):
        gaps += [letter] * (len(w) - 1) + ([word] if i < len(words) - 1 else [])
    return joined, run(joined, gaps)


def test_a_word_gap_without_a_space_glyph_becomes_a_space() -> None:
    text, glyphs = tracked(["Custom", "Computer", "Programming"], -0.024, 0.103)
    assert respace(text, glyphs) == "Custom Computer Programming"


def test_tight_tracking_inside_a_word_is_never_split() -> None:
    text, glyphs = tracked(["Distributors"], -0.024, 0.0)
    assert respace(text, glyphs) == "Distributors"


def test_letter_spaced_capitals_are_not_split() -> None:
    """Travelers sets capitals at up to 0.06 em: the widest gap inside a word in the corpus."""
    text, glyphs = tracked(["GENERAL"], 0.06, 0.0)
    assert respace(text, glyphs) == "GENERAL"


def test_a_brand_name_with_an_inner_capital_is_not_split() -> None:
    """A text rule (lowercase then uppercase) would break these; geometry does not."""
    for name in ("AmTrust", "ezBOP", "biBERK", "VoIP"):
        text, glyphs = tracked([name], 0.0, 0.0)
        assert respace(text, glyphs) == name


def test_an_existing_space_is_not_doubled() -> None:
    text = "Janitorial Supplies"
    glyphs = run(text, [0.0] * 9 + [0.3] + [0.0] * 8)  # a wide gap beside the space glyph
    assert respace(text, glyphs) == text


def test_glyphs_that_do_not_match_the_text_leave_it_unchanged() -> None:
    text, glyphs = tracked(["Electrical", "Equipment"], -0.024, 0.103)
    assert respace(text, glyphs[:-1]) == text  # one glyph short
    assert respace(text, run("Something else", [])) == text
    assert respace(text, []) == text


def test_a_gap_at_the_threshold_is_not_a_space() -> None:
    """Measured: no gap anywhere in the corpus between 0.08 and 0.10 em; the line sits inside."""
    assert respace(*tracked(["ab", "cd"], 0.0, 0.08)) == "abcd"
    assert respace(*tracked(["ab", "cd"], 0.0, 0.10)) == "ab cd"
