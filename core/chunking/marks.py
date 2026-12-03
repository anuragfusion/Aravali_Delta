"""Marks: the coloured symbols that carry appetite in a symbol-coded matrix.

A colour means nothing by itself (its meaning is in that document's legend), so this module only
FINDS marks and groups the several shapes one icon is drawn from. It never interprets a colour.
"""

import unicodedata
from collections.abc import Collection

from core.models.blocks import BBox, Page, Shape
from core.models.tables import Mark

# VERIFY: that an appetite mark is a coloured shape of 5-30 points; seen only on Chubb (9 pt squares)
# and Travelers (11 pt icons). A carrier with other sizes is reported (`marks_without_table`), never
# guessed (docs/verify.md).
MIN_SIZE, MAX_SIZE = 5.0, 30.0  # points: an icon, not a panel or a rule
MIN_CHROMA = 48  # 0-255 spread between channels; greys and white are not marks


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[0:2], 16), int(colour[2:4], 16), int(colour[4:6], 16)


def is_chromatic(colour: str | None) -> bool:
    if not colour or len(colour) != 6:
        return False
    rgb = _rgb(colour)
    return max(rgb) - min(rgb) >= MIN_CHROMA


def shape_colour(shape: Shape) -> str | None:
    """A filled icon uses its fill; a hollow ring (white fill, coloured outline) uses its stroke."""
    if is_chromatic(shape.fill):
        return shape.fill
    if is_chromatic(shape.stroke):
        return shape.stroke
    return None


def same_colour(a: str, b: str, tolerance: int = 24) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(_rgb(a), _rgb(b), strict=True))


def _components(items: list[tuple[BBox, str]]) -> list[list[int]]:
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (box_i, col_i) in enumerate(items):
        for j in range(i + 1, len(items)):
            box_j, col_j = items[j]
            if same_colour(col_i, col_j) and box_i.overlaps(box_j, pad=0.5):
                parent[find(j)] = find(i)
    groups: dict[int, list[int]] = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def group_marks(page: Page) -> list[Mark]:
    """One Mark per icon: overlapping same-coloured shapes are one icon (a ring plus its inner bars)."""
    items = [
        (s.box, c)
        for s in page.shapes
        if (c := shape_colour(s)) and s.box.w <= MAX_SIZE and s.box.h <= MAX_SIZE
    ]
    marks = []
    for group in _components(items):
        box = items[group[0]][0]
        for i in group[1:]:
            box = box.union(items[i][0])
        largest = max(group, key=lambda i: items[i][0].w * items[i][0].h)
        w, h = box.w, box.h
        if MIN_SIZE <= w <= MAX_SIZE and MIN_SIZE <= h <= MAX_SIZE and 0.5 <= w / h <= 2.0:
            marks.append(Mark(box, items[largest][1], page.number))
    return marks


def cluster_1d(values: list[float], gap: float) -> list[list[int]]:
    """Indices of `values` grouped so that consecutive sorted values within `gap` share a group."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    groups: list[list[int]] = []
    for i in order:
        if groups and values[i] - values[groups[-1][-1]] <= gap:
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


# VERIFY: that Unicode "other symbol" and private-use characters are table symbols (AmTrust "\u25a0", CNA
# Wingdings check mark at U+F050). Bullets and dingbats may need excluding on other guides (docs/verify.md).
def is_symbol_char(ch: str) -> bool:
    """A symbol, not a letter or punctuation: a square, a check mark, or a private-use font glyph
    (Wingdings and the like, which mean nothing as text and everything in the guide's key)."""
    return len(ch) == 1 and unicodedata.category(ch) in ("So", "Co", "Sk")


def glyph_marks(page: Page) -> list[Mark]:
    """A coloured symbol character is a mark whose colour is the appetite (AmTrust's "\u25a0")."""
    return [
        Mark(w.box, w.colour, page.number, w.text.strip())
        for w in page.words
        if w.rotation == 0.0
        and w.colour
        and is_chromatic(w.colour)
        and is_symbol_char(w.text.strip())
    ]


def symbol_marks(page: Page, symbols: Collection[str], skip: Collection[BBox] = ()) -> list[Mark]:
    """Words that are exactly one of the guide's key symbols (a check mark, "X", "Y", "N/A").
    Key lines themselves are skipped. The grid logic then decides whether they form a table."""
    out = []
    for w in page.words:
        t = w.text.strip()
        if (
            w.rotation == 0.0
            and _is_marking(t, symbols)
            and not any(w.box.overlaps(b) for b in skip)
        ):
            out.append(Mark(w.box, "", page.number, t))
    return out


# VERIFY: "*/check" means a cell marked twice and both meanings are reported (docs/verify.md)
def _is_marking(text: str, symbols: Collection[str]) -> bool:
    """One key symbol, or several joined by "/" ("*/\u2713": a cell the guide marks twice). A symbol
    that itself contains a slash ("N/A") matches directly and is never split."""
    if text in symbols:
        return True
    parts = text.split("/")
    return len(parts) > 1 and all(p in symbols for p in parts)
