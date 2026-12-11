"""The LiteParse adapter, against a tiny PDF built by hand (no network, no fixtures)."""

import pytest

from core.chunking.marks import is_chromatic
from core.chunking.parse import parse_pdf

pytestmark = pytest.mark.unit


def tiny_pdf() -> bytes:
    """One page 300x800: 'Hello World' near the top, and a green square at PDF y 600-620."""
    content = b"0.25 0.68 0.29 rg 100 600 20 20 re f BT /F1 12 Tf 100 700 Td (Hello World) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 800] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1,
        xref,
    )


def test_text_and_shapes_come_back_with_top_left_coordinates() -> None:
    page = parse_pdf(tiny_pdf()).pages[0]
    hello = next(w for w in page.words if "Hello" in w.text)
    assert (
        95 < hello.box.x0 < 105 and 80 < hello.box.y0 < 100
    )  # PDF y 700 of 800 is ~100 from the top
    green = next(s for s in page.shapes if s.fill and is_chromatic(s.fill))
    assert green.fill is not None and green.fill.startswith(("3f", "40")) and len(green.fill) == 6
    assert (
        175 < green.box.y0 < 185 and round(green.box.w) == 20
    )  # PDF y 600-620 -> 180-200 from the top


def test_the_parser_and_its_version_are_recorded() -> None:
    doc = parse_pdf(tiny_pdf())
    assert doc.parser == "liteparse" and doc.parser_version


def test_a_page_can_be_rendered_and_the_square_is_green_on_it() -> None:
    from core.chunking.parse import render_pages
    from core.chunking.render import PageImage

    png = render_pages(tiny_pdf(), [1])[1]
    page = parse_pdf(tiny_pdf()).pages[0]
    green = next(s for s in page.shapes if s.fill and is_chromatic(s.fill))
    seen = PageImage.from_png(png, page.width).colour_at(green.box)
    assert (
        seen is not None and seen[2:4] > seen[0:2] and seen[2:4] > seen[4:6]
    )  # more green than red or blue


def test_each_word_keeps_the_name_of_its_font() -> None:
    hello = next(w for w in parse_pdf(tiny_pdf()).pages[0].words if "Hello" in w.text)
    assert hello.font is not None and "helvetica" in hello.font.lower()


def test_respacing_a_word_keeps_its_font() -> None:
    from core.chunking.parse import _respaced
    from core.models.blocks import BBox, Glyph, Word

    glyphs = [Glyph("a", BBox(0, 0, 5, 10)), Glyph("b", BBox(50, 0, 55, 10))]  # a word gap between
    word = Word("ab", BBox(0, 0, 55, 10), font="XYZABC+Body-Regular")
    spaced = _respaced(word, glyphs, [g.box.cx for g in glyphs])
    assert spaced.text == "a b" and spaced.font == "XYZABC+Body-Regular"
