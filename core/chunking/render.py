"""Check the parse against the RENDERED page.

The vector data says what a shape is filled with; the page shows what a reader sees. They can
differ: Chubb lays an image over some squares, so the vector says green where a reader sees orange,
and no consistency check on the vector data can notice. What the page shows wins (ADR 0016), the
difference is reported, and a colour the legend does not define quarantines the table.

The same pixels recover a symbol drawn as an image (Chubb's "+"): a dark mark on a coloured square.
"""

import io
import math

from PIL import Image

from core.models.blocks import BBox

TOLERANCE = 45  # per channel: anti-aliasing and scaling blend edge pixels
CHROMA = 60  # a pixel counts as coloured when its channels spread at least this much
DARK = 90  # a pixel counts as dark when every channel is below this


class PageImage:
    """A rendered page. Coordinates in, points; pixels inside."""

    def __init__(self, image: Image.Image, page_width: float) -> None:
        self._im = image.convert("RGB")
        self._scale = image.width / page_width

    @classmethod
    def from_png(cls, png: bytes, page_width: float) -> "PageImage":
        return cls(Image.open(io.BytesIO(png)), page_width)

    def _pixels(self, box: BBox) -> list[tuple[int, int, int]]:
        s = self._scale
        crop = self._im.crop(
            (int(box.x0 * s), int(box.y0 * s), math.ceil(box.x1 * s), math.ceil(box.y1 * s))
        )
        raw = crop.tobytes()
        return list(zip(raw[0::3], raw[1::3], raw[2::3], strict=True))

    def colour_at(self, box: BBox) -> str | None:
        """The colour of the mark inside `box` ('rrggbb'), or None if nothing coloured is there."""
        px = [p for p in self._pixels(box) if max(p) - min(p) >= CHROMA]
        if not px:
            return None
        mid = [sorted(p[i] for p in px)[len(px) // 2] for i in range(3)]
        return "".join(f"{v:02x}" for v in mid)

    def ink_share(self, box: BBox) -> float | None:
        """Share of the pixels in `box` that are coloured (CHROMA); None when the box has no pixels."""
        px = self._pixels(box)
        return sum(1 for p in px if max(p) - min(p) >= CHROMA) / len(px) if px else None

    def dark_fraction(self, box: BBox) -> float:
        px = self._pixels(box)
        return sum(1 for p in px if max(p) < DARK) / len(px) if px else 0.0
