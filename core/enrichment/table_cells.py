"""The point check for the tables reader (ADR 0058, T2): each cell the model names is checked on the
page at ONE point, never trusted.

CONTRACT (fixed before T2-T4 were built in parallel; change only with the T3/T4 owners):
- `text_keys(pages, legend) -> TextKeys`: a TEXT key ("Y=Yes", "N: No") is a legend entry whose printed
  mark is short text printed immediately before its wording on the text layer (separator optional:
  "=", ":", "-"). Measured on the page, never taken from the model's mark string alone (D2).
- `check_page(page, image, reading, labels, keys, text, cfg) -> tuple[CellMeaning, ...]`: one
  CellMeaning per cell the model gave on this page, `label` = the VERIFIED class label it matched (from
  `labels`), `header` = the column header as found on the page, `wording` = the key wording the cell
  matched (text key or measured mark) or None with `reason`. Pure: no IO, no model.

How (every number read off the page, ADR 0055 locality):
- A text key needs BOTH the legend reader's mark (not a hint) and that same token printed on the
  candidate's page right before the wording: one run ("Y=Yes", "Y = Yes", "Y: Yes") or a token word
  and the label beside it (label_beside). One token for two wordings, or two tokens for one: refused.
- A row label must be one of the verified class labels and be placed (grid.place_labels). Its band is
  its box widened by half the median pitch of the table's placed labels, clipped at the midpoints with
  its neighbours (one placed row: its own box).
- A header is found as whole runs, consecutive on a line (a gap of at most a word's height), or over
  two stacked lines, or as a rotated run (headers.rotated_runs), above the table's first placed row,
  exactly once. Its band runs to the midpoints with the neighbouring found headers' centres (the outer
  edge mirrored; one header: its own extent). A header not found or found twice gives header None.
- A TEXT cell: everything printed in the box reads as the cell's text, then a text key names it.
  A MARK cell: exactly one mark in the box, matched by cell_match; the model's description is unread.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

from core.chunking.cell_match import UNMEASURABLE, measure
from core.chunking.grid import (
    LABEL_FOUND_TWICE,
    LABEL_NOT_PLACED,
    OK,
    TWO_MARKS,
    occurrences,
    place_labels,
)
from core.chunking.headers import box_of
from core.chunking.label_beside import plain_words
from core.chunking.marks import glyph_marks, group_marks
from core.chunking.page_key import PageKeys
from core.chunking.render import PageImage
from core.chunking.tables_schema import ReadCell, ReadTable, TablesReading
from core.chunking.vision import norm
from core.config.settings import WrapGeometry
from core.enrichment.grid_rows import (
    CellConfig,
    CellMeaning,
    _token_marks,
    _without_fills,
)
from core.enrichment.mark_groups import mark_key
from core.enrichment.table_headers import HEADER_FOUND_TWICE as HEADER_FOUND_TWICE
from core.enrichment.table_headers import HEADER_NOT_FOUND as HEADER_NOT_FOUND
from core.enrichment.table_headers import (
    Fence,
    _Head,
    _heads,
    _next_right,
    _runs,
    _starts_line,
    fence,
)
from core.enrichment.text_keys import (  # re-exported: the T2 contract names them here
    KEY_REASONS as KEY_REASONS,
)
from core.enrichment.text_keys import MARK_NOT_TEXT as MARK_NOT_TEXT
from core.enrichment.text_keys import NO_TOKEN as NO_TOKEN
from core.enrichment.text_keys import SAME_TOKEN as SAME_TOKEN
from core.enrichment.text_keys import TOKENS_DISAGREE as TOKENS_DISAGREE
from core.enrichment.text_keys import TextKeys as TextKeys
from core.enrichment.text_keys import _forms, _tok
from core.enrichment.text_keys import text_keys as text_keys
from core.models.blocks import BBox, Page
from core.models.tables import Mark

ROW_NOT_A_CLASS = "row_not_a_verified_class"  # with grid's label reasons: the cell is not in a grid
TEXT_NOT_AT_CELL = "text_not_at_cell"
TEXT_NOT_A_KEY = "text_not_a_key"
NO_MARK_AT_CELL = "no_mark_at_cell"
REASONS = (
    ROW_NOT_A_CLASS,
    HEADER_NOT_FOUND,
    HEADER_FOUND_TWICE,
    TEXT_NOT_AT_CELL,
    TEXT_NOT_A_KEY,
    NO_MARK_AT_CELL,
)
Band = tuple[float, float]


@dataclass(frozen=True)
class _Placed:
    verified: Mapping[str, str | None]  # the model's row label -> the verified class, or None
    boxes: Mapping[str, BBox]
    refused: Mapping[str, str]


@dataclass(frozen=True)
class _Ctx:
    page: Page
    image: PageImage | None
    keys: PageKeys
    text: TextKeys
    cfg: CellConfig
    marks: tuple[Mark, ...]


@dataclass(frozen=True)
class _Table:
    boxes: Mapping[str, BBox]  # verified label -> placed box
    rows: Mapping[str, Band]
    heads: Mapping[str, _Head | str]  # column -> header found, or why not
    cols: Mapping[str, Band]


def _joined(page: Page, label: str) -> list[BBox]:
    """A label the parser split into runs on one line: runs joined equal it, starting and ending the
    line (a prefix of a longer line is not the label)."""
    words, target = plain_words(page), norm(label)
    return [
        box_of(seq)
        for w in words
        if _starts_line(words, w)
        for seq, acc in _runs(words, w, target)
        if acc == target and len(seq) > 1 and _next_right(words, seq[-1]) is None
    ]


def _place(
    page: Page, labels: list[str], wrap: WrapGeometry | None
) -> tuple[dict[str, BBox], dict[str, str]]:
    placed = place_labels(page, labels, wrap)
    boxes, refused = dict(placed.boxes), dict(placed.refused)
    for label in [k for k, why in refused.items() if why == LABEL_NOT_PLACED]:
        found = _joined(page, label)
        if found:
            del refused[label]
            if len(found) == 1:
                boxes[label] = found[0]
            else:
                refused[label] = LABEL_FOUND_TWICE
    return boxes, refused


def _col_bands(heads: Mapping[str, _Head]) -> dict[str, Band]:
    items = sorted(heads.items(), key=lambda kv: kv[1].cx)
    if len(items) < 2:
        return {col: (h.box.x0, h.box.x1) for col, h in items}
    cx = [h.cx for _, h in items]
    mids = [(a + b) / 2 for a, b in pairwise(cx)]
    los = [2 * cx[0] - mids[0], *mids]
    his = [*mids, 2 * cx[-1] - mids[-1]]
    return {col: (lo, hi) for (col, _), lo, hi in zip(items, los, his, strict=True)}


def _row_bands(boxes: Mapping[str, BBox]) -> dict[str, Band]:
    items = sorted(boxes.items(), key=lambda kv: kv[1].cy)
    if len(items) < 2:
        return {label: (b.y0, b.y1) for label, b in items}
    half = median(b.cy - a.cy for (_, a), (_, b) in pairwise(items)) / 2
    mids = [(a.y1 + b.y0) / 2 for (_, a), (_, b) in pairwise(items)]
    los = [-float("inf"), *mids]
    his = [*mids, float("inf")]
    return {
        label: (max(b.y0 - half, lo), min(b.y1 + half, hi))
        for (label, b), lo, hi in zip(items, los, his, strict=True)
    }


def _inside(box: BBox, inner: BBox) -> bool:
    return box.x0 <= inner.cx < box.x1 and box.y0 <= inner.cy < box.y1


def _fmt(b: BBox) -> str:
    return f"{b.x0:.1f},{b.y0:.1f},{b.x1:.1f},{b.y1:.1f}"


Got = tuple[
    str | None, str, bool, tuple[tuple[str, str], ...]
]  # wording, reason, near miss, evidence


def _text_cell(ctx: _Ctx, box: BBox, printed: str) -> Got:
    inside = sorted(
        (w for w in plain_words(ctx.page) if _inside(box, w.box)),
        key=lambda w: (w.box.y0, w.box.x0),
    )
    seen = " ".join(w.text for w in inside)
    if not inside or _tok(seen) != _tok(printed):
        return None, TEXT_NOT_AT_CELL, False, ()
    wording = ctx.text.keys.get(_tok(printed))
    return wording, OK if wording else TEXT_NOT_A_KEY, False, (("cell_text", seen),)


def _symbols(ctx: _Ctx, box: BBox) -> list[Mark]:
    """Words in the box that are only symbols ("•", "✓"): a mark printed as text, found with no key."""
    return [
        Mark(w.box, w.colour or "", ctx.page.number, w.text.strip())
        for w in plain_words(ctx.page)
        if _inside(box, w.box) and w.text.strip() and not any(ch.isalnum() for ch in w.text)
    ]


def _mark_cell(ctx: _Ctx, box: BBox) -> Got:
    """Exactly one mark in the box; its measured group is the cell's value (ADR 0058 option 1: a person
    confirms what each group means; no legend geometry)."""
    inside = [m for m in ctx.marks if _inside(box, m.box)] or _symbols(ctx, box)
    if len(inside) != 1:
        return None, TWO_MARKS if inside else NO_MARK_AT_CELL, False, ()
    sig = measure(ctx.image, inside[0], [])
    key = None if sig is None else mark_key(sig, ctx.cfg.ink_step)
    if sig is None or key is None:
        return None, UNMEASURABLE, False, ()
    ink = "" if sig.ink is None else f"{sig.ink:.3f}"
    return key, OK, False, (("cell_signature", f"{sig.glyph or ''}|{sig.colour or ''}|{ink}"),)


def _one(ctx: _Ctx, tab: _Table, label: str, why: str | None, cell: ReadCell) -> CellMeaning:
    head = tab.heads[cell.column.strip()]
    if why is None and isinstance(head, str):
        why = head
    if why is not None or isinstance(head, str):
        return CellMeaning(label, None, None, why or "", False, ())
    (x0, x1), (y0, y1) = tab.cols[cell.column.strip()], tab.rows[label]
    box = BBox(x0, y0, x1, y1)
    got = _text_cell(ctx, box, cell.text) if cell.text is not None else _mark_cell(ctx, box)
    where = (("cell_box", _fmt(box)), ("label_box", _fmt(tab.boxes[label])),
             ("header_box", _fmt(head.box)))  # fmt: skip
    return CellMeaning(label, head.text, got[0], got[1], got[2], where + got[3])


def _verified(label: str, labels: Sequence[str]) -> str | None:
    hits = [v for v in dict.fromkeys(labels) if _forms(v) & _forms(label)]
    return hits[0] if len(hits) == 1 else None


def _holds(ctx: _Ctx, line: BBox, cells: Sequence[ReadCell], cols: Mapping[str, Band]) -> bool:
    """Every cell the model gave whose column was found is printed on this line: its text in the
    column, or a mark there. A line with no cell to check holds nothing."""
    checked = [c for c in cells if c.column.strip() in cols]
    for c in checked:
        x0, x1 = cols[c.column.strip()]
        box = BBox(x0, line.y0, x1, line.y1)
        if c.text is None:
            ok = any(_inside(box, m.box) for m in ctx.marks)
        else:
            seen = sorted(
                (w for w in plain_words(ctx.page) if _inside(box, w.box)), key=lambda w: w.box.x0
            )
            ok = _tok(" ".join(w.text for w in seen)) == _tok(c.text)
        if not ok:
            return False
    return bool(checked)


def _settle(
    ctx: _Ctx,
    cells: Mapping[str, list[ReadCell]],
    boxes: dict[str, BBox],
    refused: dict[str, str],
    cols: Mapping[str, Band],
) -> None:
    """A label printed twice (a heading over its group, say) is the one copy whose line holds the
    model's cells for it (`cells`: verified label -> its cells); none or both: still refused."""
    for label in [k for k, why in refused.items() if why == LABEL_FOUND_TWICE]:
        found = occurrences(ctx.page, label, ctx.cfg.wrap) or _joined(ctx.page, label)
        on = [b for b in found if _holds(ctx, b, cells.get(label, []), cols)]
        if len(on) == 1:
            boxes[label] = on[0]
            del refused[label]


def _placed(ctx: _Ctx, t: ReadTable, labels: Sequence[str]) -> _Placed:
    verified = {r.label: _verified(r.label, labels) for r in t.rows}
    boxes, refused = _place(ctx.page, [v for v in verified.values() if v], ctx.cfg.wrap)
    return _Placed(verified, boxes, refused)


def _span(p: _Placed) -> BBox | None:
    b = list(p.boxes.values())
    if not b:
        return None
    return BBox(
        min(x.x0 for x in b), min(x.y0 for x in b), max(x.x1 for x in b), max(x.y1 for x in b)
    )


def _table(ctx: _Ctx, t: ReadTable, p: _Placed, region: Fence) -> list[CellMeaning]:
    verified, boxes, refused = p.verified, dict(p.boxes), dict(p.refused)
    top = min((b.y0 for b in boxes.values()), default=-float("inf"))
    heads = _heads(ctx.page, t.columns, top, region)
    found = {c: h for c, h in heads.items() if isinstance(h, _Head)}
    cols = _col_bands(found)
    by_label: dict[str, list[ReadCell]] = {}
    for r in t.rows:
        by_label.setdefault(verified[r.label] or "", []).extend(r.cells)
    _settle(ctx, by_label, boxes, refused, cols)
    tab = _Table(boxes, _row_bands(boxes), heads, cols)
    out: list[CellMeaning] = []
    for r in t.rows:
        label = verified[r.label]
        why = ROW_NOT_A_CLASS if label is None else refused.get(label)
        out += [_one(ctx, tab, label or r.label, why, c) for c in r.cells]
    return out


def _marks(page: Page, keys: PageKeys) -> tuple[Mark, ...]:
    """The page's marks as grid_rows.read_cells finds them: drawn, glyph and key-token marks, a fill
    holding a glyph or token being that mark's cell (ADR 0055 B6)."""
    drawn = group_marks(page) + glyph_marks(page)
    tokens = _token_marks(page, keys, {m.box for m in drawn})
    return tuple(_without_fills(drawn, [m for m in drawn if m.symbol] + tokens) + tokens)


def check_page(  # noqa: PLR0913  # the page, its image, the reply and the three things it is checked against
    page: Page,
    image: PageImage | None,
    reading: TablesReading,
    labels: Sequence[str],
    keys: PageKeys,
    text: TextKeys,
    cfg: CellConfig,
) -> tuple[CellMeaning, ...]:
    tables = reading.cleaned().tables
    if not tables:
        return ()
    ctx = _Ctx(page, image, keys, text, cfg, _marks(page, keys))
    placed = [_placed(ctx, t, labels) for t in tables]
    spans = [_span(p) for p in placed]
    others = [
        [s for j, s in enumerate(spans) if j != i and s is not None] for i in range(len(spans))
    ]
    regions = [fence(s, o) for s, o in zip(spans, others, strict=True)]
    return tuple(
        c for t, p, r in zip(tables, placed, regions, strict=True) for c in _table(ctx, t, p, r)
    )
