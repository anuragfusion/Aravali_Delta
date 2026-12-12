"""The LiteParse adapter, against a tiny PDF built by hand (no network, no fixtures)."""

from collections.abc import Callable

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


def _fake_renderer(
    monkeypatch: pytest.MonkeyPatch, size_at: Callable[[int], int]
) -> list[tuple[list[int], int]]:
    from core.chunking import parse

    calls: list[tuple[list[int], int]] = []

    def fake(data: bytes, pages: list[int], dpi: int = 100) -> dict[int, bytes]:
        calls.append((pages, dpi))
        return {p: b"x" * size_at(dpi) for p in pages}

    monkeypatch.setattr(parse, "render_pages", fake)
    return calls


LIMIT = 5_242_880


def test_pages_under_the_limit_keep_the_reader_dpi(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.chunking.parse import render_within

    calls = _fake_renderer(monkeypatch, lambda dpi: 1000)
    out = render_within(b"pdf", [1, 2], 130, LIMIT, 72)
    assert calls == [([1, 2], 130)] and set(out) == {1, 2}


def test_an_image_over_the_limit_is_rerendered_at_a_lower_dpi_until_it_fits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.chunking.parse import render_within

    calls = _fake_renderer(monkeypatch, lambda dpi: dpi * dpi * 300)  # 130 dpi: 5.07 MB raw, over
    out = render_within(b"pdf", [1, 2], 130, LIMIT, 72)
    assert calls[0] == ([1, 2], 130) and all(pg in ([1], [2]) for pg, _ in calls[1:])
    assert {pg[0] for pg, _ in calls[1:]} == {1, 2} and calls[-1][1] < 130
    assert -(-len(out[1]) // 3) * 4 <= LIMIT


def test_an_image_that_does_not_fit_at_the_minimum_dpi_is_still_sent_at_the_minimum_dpi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.chunking.parse import render_within

    calls = _fake_renderer(monkeypatch, lambda dpi: 9_000_000)
    out = render_within(b"pdf", [3], 130, LIMIT, 72)
    assert 3 in out and calls[-1] == ([3], 72)  # kept: the gateway rejects it, never text-only


def test_the_limit_is_on_the_base64_size_not_the_raw_size(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.chunking.parse import render_within

    calls = _fake_renderer(monkeypatch, lambda dpi: 4_000_000 if dpi == 130 else 1_000_000)
    out = render_within(b"pdf", [1], 130, LIMIT, 72)  # 4,000,000 raw = 5,333,336 b64 > limit
    assert len(calls) == 2 and len(out[1]) == 1_000_000
