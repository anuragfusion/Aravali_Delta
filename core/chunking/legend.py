"""Find a legend: swatches (or glyphs) each followed by a label, in one strip.

The meaning of a colour comes from here and nowhere else. If no legend is found the matrix is
quarantined; "green means write" is never assumed (the evidence-first rule).
"""

import re

from core.chunking.marks import cluster_1d, glyph_marks, group_marks, is_symbol_char, same_colour
from core.models.blocks import BBox, Page, Word
from core.models.tables import Legend, LegendEntry, Mark

# VERIFY: that a lone "+", check mark or asterisk next to a swatch strip defines a symbol, and that the
# same symbol on a mark adds that meaning (docs/verify.md). Unseen carriers may use other glyphs.
GLYPHS = {"+", "✓", "✔", "*"}
_NEAR = 14.0  # a label starts at most this far right of its swatch
_JOIN = 12.0  # words closer than this on a line are one label
_STRIP = 8.0  # swatches whose centres differ by less than this share a strip


def _plain(page: Page) -> list[Word]:
    return [w for w in page.words if w.rotation == 0.0]


def _is_symbol_word(w: Word) -> bool:
    t = w.text.strip()
    return t in GLYPHS or is_symbol_char(t)


def _between(a: Word, b: Word, swatches: tuple[BBox, ...]) -> bool:
    """A swatch sits on the line between the end of `a` and the start of `b`."""
    return any(a.box.x1 <= s.cx <= b.box.x0 and abs(s.cy - b.box.cy) <= 8.0 for s in swatches)


def _line_after(words: list[Word], first: Word, swatches: tuple[BBox, ...] = ()) -> list[Word]:
    """`first` plus the words continuing on its line, left to right, until a gap, a symbol or a swatch:
    in a legend printed on one line the next swatch starts the next label (ADR 0061)."""
    same = sorted(
        (w for w in words if abs(w.box.cy - first.box.cy) <= 3.0 and w.box.x0 >= first.box.x0),
        key=lambda w: w.box.x0,
    )
    out = [same[0]]
    for w in same[1:]:
        if (
            w.box.x0 - out[-1].box.x1 > _JOIN
            or _is_symbol_word(w)
            or _between(out[-1], w, swatches)
        ):
            break
        out.append(w)
    return out


def _label(
    words: list[Word], anchor: BBox, swatches: tuple[BBox, ...] = ()
) -> tuple[str, list[BBox]] | None:
    """The label to the right of a swatch or glyph, with one continuation line below it."""
    near = [
        w
        for w in words
        if abs(w.box.cy - anchor.cy) <= max(anchor.h, 8.0) and -1.0 <= w.box.x0 - anchor.x1 <= _NEAR
    ]
    if not near:
        return None
    first = min(near, key=lambda w: w.box.x0)
    line = _line_after(words, first, swatches)
    parts, boxes = [w.text for w in line], [w.box for w in line]
    below = [
        w
        for w in words
        if abs(w.box.x0 - first.box.x0) <= 3.0
        and -4.0 <= w.box.y0 - line[0].box.y1 <= 6.0
        and w.box.y0 > line[0].box.y0 + 2.0
        and w not in line
    ]
    if below:
        cont = _line_after(words, min(below, key=lambda w: w.box.y0), swatches)
        parts += [w.text for w in cont]
        boxes += [w.box for w in cont]
    return " ".join(parts), boxes


def _glyph_entries(words: list[Word], strip_cy: float) -> list[tuple[str, str, list[BBox]]]:
    out = []
    for w in words:
        if w.text.strip() in GLYPHS and abs(w.box.cy - strip_cy) <= 14.0:
            lab = _label(words, w.box)
            if lab:
                out.append((w.text.strip(), lab[0], [w.box, *lab[1]]))
    return out


def discover_legend(page: Page, marks: list[Mark]) -> tuple[Legend | None, list[Mark]]:
    """Returns the legend (or None) and the marks that are NOT legend swatches."""
    words = _plain(page)
    boxes_of = tuple(m.box for m in marks)
    labelled = [(m, lab) for m in marks if (lab := _label(words, m.box, boxes_of))]
    if len({m.colour for m, _ in labelled}) < 2:
        return None, marks
    groups = cluster_1d([m.box.cy for m, _ in labelled], _STRIP)
    best = max(groups, key=lambda g: len({labelled[i][0].colour for i in g}))
    chosen = [labelled[i] for i in best]
    if len({m.colour for m, _ in chosen}) < 2:
        return None, marks
    entries: list[LegendEntry] = []
    boxes: list[BBox] = []
    for m, (text, bxs) in chosen:
        # the same colour under another label is a second swatch (a ring beside a dot): both are kept
        # and the mark's fill decides (`entry_for`); the same colour and label twice is one entry
        if not any(same_colour(m.colour, e.colour) and e.label == text for e in entries):
            entries.append(LegendEntry(m.colour, text, m.box))
        boxes += bxs
    strip_cy = sum(m.box.cy for m, _ in chosen) / len(chosen)
    glyphs = _glyph_entries(words, strip_cy)
    for _, _, bxs in glyphs:
        boxes += bxs
    swatches = {id(m) for m, _ in chosen}
    rest = [m for m in marks if id(m) not in swatches]
    legend = Legend(page.number, tuple(entries), tuple((g, t) for g, t, _ in glyphs), tuple(boxes))
    return legend, rest


def legend_for(legends: dict[int, Legend], page: int) -> Legend | None:
    """The page's own legend, else the nearest earlier one, else any in the document."""
    if page in legends:
        return legends[page]
    earlier = [p for p in legends if p < page]
    if earlier:
        return legends[max(earlier)]
    return legends[min(legends)] if legends else None


# --- text keys: "Y=Yes N=No", or a line that starts with its symbol -------------------------------
_PAIR = re.compile(r"(?:^|(?<=\s))([A-Za-z/]{1,4})=(.+?)(?=\s+[A-Za-z/]{1,4}=|$)")
_LEAD = re.compile(r"^(\S)\s+(\S.{5,})$")
_KEY_SPAN = 100.0  # points: the lines of one key sit together
# VERIFY: that a key line starting with a lone capital "X" defines a symbol (CNA: "X Selectively or not
# written"). Seen once; a line like "X Ray Laboratories" would match but needs a second key line nearby to
# count (docs/verify.md).
_LONE_LETTERS = {"X"}  # a capital that may be a key symbol when its line leads with it


def _key_from_word(words: list[Word], w: Word) -> tuple[list[LegendEntry], list[BBox]]:
    pairs = _PAIR.findall(w.text)
    if len(pairs) >= 2:
        return [LegendEntry("", label.strip(), w.box, sym) for sym, label in pairs], [w.box]
    lead = _LEAD.match(w.text)
    if lead and (is_symbol_char(lead.group(1)) or lead.group(1) in _LONE_LETTERS):
        return [LegendEntry("", lead.group(2).strip(), w.box, lead.group(1))], [w.box]
    lone = w.text.strip()
    if is_symbol_char(lone) or lone == "*":
        lab = _label(words, w.box)
        if lab:
            return [LegendEntry("", lab[0], w.box, lone)], [w.box, *lab[1]]
    return [], []


def discover_text_key(page: Page) -> tuple[list[LegendEntry], list[BBox]]:
    """A key that defines symbols or letters in words: 'Key: Y=Yes N=No', or lines such as
    '(check) Actively written' / 'X Selectively or not written'. Needs two or more entries close
    together, so one stray 'X marks the spot' is not a key."""
    words = _plain(page)
    entries: list[LegendEntry] = []
    boxes: list[BBox] = []
    for w in words:
        e, b = _key_from_word(words, w)
        entries += e
        boxes += b
    if len(entries) < 2:
        return [], []
    ys = [e.box.cy for e in entries]
    if max(ys) - min(ys) > _KEY_SPAN:
        return [], []
    return entries, boxes


def shares_colour(legend: Legend, colour: str) -> bool:
    """Two or more swatches of the legend have this colour."""
    return sum(1 for e in legend.entries if e.colour and same_colour(colour, e.colour)) > 1


def _by_colour(legend: Legend, mark: Mark) -> LegendEntry | None:
    """The swatch of the mark's colour. Where two share it (a ring and a dot, ADR 0061) the fill read
    from the rendered page decides; an unread or unmatched fill decides nothing: never the first one."""
    same = [e for e in legend.entries if e.colour and same_colour(mark.colour, e.colour)]
    if len(same) < 2:
        return same[0] if same else None
    fit = [e for e in same if e.hollow is not None and e.hollow == mark.hollow]
    return fit[0] if len(fit) == 1 else None


def entry_for(legend: Legend | None, mark: Mark) -> LegendEntry | None:
    """What the guide says this mark means: by colour for a coloured mark, by symbol otherwise."""
    if legend is None:
        return None
    if mark.colour:
        return _by_colour(legend, mark)
    direct = next((e for e in legend.entries if e.symbol and e.symbol == mark.symbol), None)
    if direct is not None or "/" not in mark.symbol:
        return direct
    parts = [
        next((e for e in legend.entries if e.symbol == p), None) for p in mark.symbol.split("/")
    ]
    if not parts or any(p is None for p in parts):
        return None
    # A cell marked twice: report BOTH meanings and choose neither (invariant 17: do not resolve it)
    label = "Both marks are shown: " + "; ".join(p.label for p in parts if p)
    return LegendEntry("", label, parts[0].box if parts[0] else BBox(0, 0, 0, 0), mark.symbol)


def find_marks_and_legend(page: Page) -> tuple[Legend | None, list[Mark]]:
    """Coloured shapes and glyphs as marks; the swatch legend and the text key merged into one
    legend. Symbol-key marks are added later, once the legend that applies to the page is known."""
    legend, rest = discover_legend(page, group_marks(page) + glyph_marks(page))
    key, boxes = discover_text_key(page)
    if not key:
        return legend, rest
    if legend is None:
        return Legend(page.number, tuple(key), (), tuple(boxes)), rest
    return Legend(
        page.number, (*legend.entries, *key), legend.glyphs, (*legend.text_boxes, *boxes)
    ), rest
