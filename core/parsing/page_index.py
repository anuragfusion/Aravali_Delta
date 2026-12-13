"""PROTOTYPE (combined reading trial, plan 2026-12-13): a page's runs and drawn marks, numbered, for a model
to point at. Pure: no IO, no model.

A run is what LiteParse returns (a word or a short phrase) with its box. A mark is a small drawn thing
(a tick, cross, dot or swatch): touching small shapes are one mark, and a run that is only a symbol is a
mark too. A mark's `signature` is its drawing in numbers (size, parts, fill, stroke), so code can tell
two kinds of icon apart without knowing what either means.

A page whose text is mostly turned a quarter or half turn (a landscape table printed sideways) is turned
upright here, by the angle the PDF itself states, so rows and columns are horizontal for every check.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

from core.models.blocks import BBox, Page, Shape, Word

# Layout parameters of this trial reader; in production they are versioned with the reader (ADR 0051).
MARK_MAX = 30.0  # a mark is at most this many points either way; larger shapes are cells or rules
MARK_MIN = 1.5  # and at least this many on its longer side
RULE_MAX = 1.0  # a drawing thinner than this either way is a rule
ASPECT_MAX = 4.0  # and so is one more than this many times longer than it is wide (a cell border)
TURN_SHARE = 0.6  # the page is turned when this share of its runs sit at one quarter or half turn
ROW_SNAP = 4.0  # runs whose tops are this close read as one line for numbering


@dataclass(frozen=True)
class Run:
    id: str
    text: str
    box: BBox
    bold: bool
    rotation: float


@dataclass(frozen=True)
class Mark:
    id: str
    box: BBox
    signature: str


@dataclass(frozen=True)
class PageIndex:
    page: int
    width: float
    height: float
    turned: float  # degrees the page was turned back to be upright (0, 90, -90, 180)
    runs: tuple[Run, ...]
    marks: tuple[Mark, ...]
    by_id: Mapping[str, Run] = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_id", {r.id: r for r in self.runs})

    def run(self, run_id: str) -> Run | None:
        return self.by_id.get(run_id)


def _turn(box: BBox, angle: float, width: float, height: float) -> BBox:
    """Where `box` lands once the page is turned back by `angle` (clockwise degrees on screen)."""

    def at(x: float, y: float) -> tuple[float, float]:
        if angle == 90.0:
            return y, width - x
        if angle == -90.0:
            return height - y, x
        return width - x, height - y  # 180

    (ax, ay), (bx, by) = at(box.x0, box.y0), at(box.x1, box.y1)
    return BBox(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))


def _page_turn(words: tuple[Word, ...]) -> float:
    text = [w for w in words if w.text.strip()]
    if not text:
        return 0.0
    angle, n = Counter(round(w.rotation) for w in text).most_common(1)[0]
    if angle in (90, -90, 180, -180) and n >= TURN_SHARE * len(text):
        return 180.0 if abs(angle) == 180 else float(angle)
    return 0.0


def _is_symbol(text: str) -> bool:
    t = text.strip()
    return 0 < len(t) <= 3 and not any(ch.isalnum() for ch in t)


def _components(boxes: list[BBox]) -> list[list[int]]:
    """Indexes of boxes that touch, transitively: the strokes of one drawn icon."""
    parent = list(range(len(boxes)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(boxes):
        for j in range(i + 1, len(boxes)):
            if a.overlaps(boxes[j], pad=0.5):
                parent[root(i)] = root(j)
    groups: dict[int, list[int]] = {}
    for i in range(len(boxes)):
        groups.setdefault(root(i), []).append(i)
    return list(groups.values())


def _shape_marks(shapes: list[Shape]) -> list[tuple[BBox, str]]:
    small = [
        sh for sh in shapes
        if sh.box.w <= MARK_MAX and sh.box.h <= MARK_MAX and max(sh.box.w, sh.box.h) >= MARK_MIN
    ]  # fmt: skip
    out = []
    for group in _components([sh.box for sh in small]):
        parts = [small[i] for i in group]
        box = parts[0].box
        for p in parts[1:]:
            box = box.union(p.box)
        long_side, short_side = max(box.w, box.h), min(box.w, box.h)
        if long_side > MARK_MAX or short_side < RULE_MAX or long_side > ASPECT_MAX * short_side:
            continue  # strokes that join into a long line, a hairline or a thin bar are a rule
        fills = "/".join(sorted({p.fill or "-" for p in parts}))
        strokes = "/".join(sorted({p.stroke or "-" for p in parts}))
        out.append((box, f"shape:{round(box.w)}x{round(box.h)}:{len(parts)}:{fills}:{strokes}"))
    return out


def index_page(page: Page) -> PageIndex:
    """Number the page's runs in reading order and find its marks, upright."""
    angle = _page_turn(page.words)
    width, height = (page.height, page.width) if abs(angle) == 90.0 else (page.width, page.height)

    def up(box: BBox) -> BBox:
        return box if angle == 0.0 else _turn(box, angle, page.width, page.height)

    words = [(up(w.box), w) for w in page.words if w.text.strip()]
    words.sort(key=lambda bw: (round(bw[0].y0 / ROW_SNAP), bw[0].x0))
    runs = tuple(
        Run(f"T{i}", w.text, box, w.bold, 0.0 if angle else w.rotation)
        for i, (box, w) in enumerate(words, start=1)
    )
    found = [(up(b), sig) for b, sig in _shape_marks(list(page.shapes))]
    found += [
        (r.box, f"glyph:{r.text.strip()}:{w.colour}")
        for r, (_, w) in zip(runs, words, strict=True)
        if _is_symbol(r.text)
    ]
    found.sort(key=lambda bs: (round(bs[0].y0 / ROW_SNAP), bs[0].x0))
    marks = tuple(Mark(f"M{i}", b, sig) for i, (b, sig) in enumerate(found, start=1))
    return PageIndex(page.number, width, height, angle, runs, marks)


def render_index(index: PageIndex) -> str:
    """The data block a model reads: one run per line, id first. Never instructions (invariant 12)."""
    head = f"page {index.page}: {index.width:.0f} x {index.height:.0f} points, origin top-left"
    lines = [head]
    for r in index.runs:
        flags = " b" if r.bold else ""
        flags += f" r{r.rotation:.0f}" if r.rotation else ""
        lines.append(f"{r.id} {r.box.x0:.0f},{r.box.y0:.0f} h{r.box.h:.0f}{flags} | {r.text}")
    return "\n".join(lines)
