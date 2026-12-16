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

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from statistics import median

from core.chunking.cell_match import match_cell
from core.chunking.grid import OK, TWO_MARKS, place_labels
from core.chunking.headers import box_of, rotated_runs
from core.chunking.label_beside import label_after, plain_words
from core.chunking.marks import glyph_marks, group_marks
from core.chunking.page_key import PageKeys
from core.chunking.render import PageImage
from core.chunking.tables_schema import ReadCell, ReadTable, TablesReading
from core.chunking.vision import norm
from core.enrichment.grid_rows import (
    KEY_INCOMPLETE,
    CellConfig,
    CellMeaning,
    _evidence,
    _token_marks,
    _without_fills,
)
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.sections_rows import text_forms
from core.models.blocks import BBox, Page, Word
from core.models.tables import Mark

ROW_NOT_A_CLASS = "row_not_a_verified_class"  # with grid's label reasons: the cell is not in a grid
HEADER_NOT_FOUND = "header_not_found"
HEADER_FOUND_TWICE = "header_found_twice"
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
# why a legend wording has no text key (TextKeys.refused)
MARK_NOT_TEXT = "mark_not_text"  # no mark, or a hint the page does not print
NO_TOKEN = "no_token_before_wording"
TOKENS_DISAGREE = "tokens_disagree"
SAME_TOKEN = "same_token_two_wordings"
KEY_REASONS = (MARK_NOT_TEXT, NO_TOKEN, TOKENS_DISAGREE, SAME_TOKEN)

_SEP = "=:-–—"
_INLINE = re.compile(r"^(\S+?)(?:\s*[=:–—]\s*|\s+-\s*|\s+)(\S.*)$")  # "Y=Yes", "Y - Yes", "Y Yes"
Band = tuple[float, float]


@dataclass(frozen=True)
class TextKeys:
    keys: Mapping[str, str] = field(
        default_factory=dict
    )  # normalised printed text -> legend wording
    refused: Mapping[str, str] = field(default_factory=dict)  # wording -> why it has no text key


def _tok(text: str) -> str:
    """A printed token as compared: NFKC, case-folded, spaces collapsed; symbols kept ("✓", "n/a")."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _forms(text: str) -> frozenset[str]:
    return frozenset(f for f in text_forms(text) if f.strip())


def _pairs(words: list[Word], w: Word) -> list[tuple[str, str]]:
    """(token, label) readings of a run: split at its separator, or the run as the token and the
    label printed beside it (a lone separator word in between is dropped)."""
    text = w.text.strip()
    out = [(m[1], m[2])] if (m := _INLINE.match(text)) else []
    tok = text.rstrip(_SEP).strip()
    if tok and (lab := label_after(words, w.box)):
        out.append((tok, lab[0].lstrip(_SEP + " ")))
    return out


def _printed(page: Page | None, c: LegendCandidate) -> set[str]:
    """The candidate's mark, when its page prints it right before the wording."""
    if page is None:
        return set()
    mark, want, words = _tok(c.mark or ""), _forms(c.wording), plain_words(page)
    hits = (
        _tok(t) == mark and bool(_forms(lab) & want) for w in words for t, lab in _pairs(words, w)
    )
    inside = re.compile(
        rf"(?:^|\s){re.escape(mark)}\s*[=:–—]\s*{re.escape(_tok(c.wording))}(?:$|\s)"
    )
    in_run = (inside.search(_tok(w.text)) for w in words)  # "Key: Y=Yes N=No" printed as one run
    return {mark} if any(hits) or any(in_run) else set()


def _shared(single: Mapping[str, str], refused: dict[str, str]) -> dict[str, str]:
    owners: dict[str, set[frozenset[str]]] = {}
    for wd, tok in single.items():
        owners.setdefault(tok, set()).add(_forms(wd))
    keys: dict[str, str] = {}
    for wd, tok in single.items():
        if len(owners[tok]) > 1:
            refused[wd] = SAME_TOKEN
        else:
            keys[tok] = wd
    return keys


def text_keys(pages: Sequence[Page], legend: Sequence[LegendCandidate]) -> TextKeys:
    by_no = {p.number: p for p in pages}
    found: dict[str, set[str]] = {}
    hinted: set[str] = set()
    for c in legend:
        if c.kind != "legend":
            continue
        if c.mark is None or not _tok(c.mark):
            hinted.add(c.wording)
            continue
        printed = _printed(by_no.get(c.page), c)
        if c.mark_is_hint and not printed:  # a hint counts only when this page prints it as a key
            hinted.add(c.wording)
            continue
        found.setdefault(c.wording, set()).update(printed)
    refused = {wd: MARK_NOT_TEXT for wd in hinted - found.keys()}
    for wd, toks in found.items():
        if len(toks) != 1:
            refused[wd] = TOKENS_DISAGREE if toks else NO_TOKEN
    single = {wd: next(iter(t)) for wd, t in found.items() if len(t) == 1}
    keys = _shared(single, refused)
    return TextKeys(keys, refused)


@dataclass(frozen=True)
class _Head:
    text: str  # as printed
    box: BBox
    cx: float  # the column's centre (a rotated header: where it starts)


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


def _next_right(words: list[Word], w: Word) -> Word | None:
    """The nearest run right of `w` on its line, at most a word's height away."""
    right = [
        v
        for v in words
        if v.box.cx > w.box.x1
        and v.box.y0 <= w.box.cy <= v.box.y1
        and v.box.x0 - w.box.x1 <= w.box.h
    ]
    return min(right, key=lambda v: v.box.x0, default=None)


def _runs(words: list[Word], start: Word, target: str) -> list[tuple[list[Word], str]]:
    """Runs from `start` rightward whose joined text is `target` or a whole-word prefix of it."""
    out: list[tuple[list[Word], str]] = []
    seq: list[Word] = []
    cur: Word | None = start
    while cur is not None:
        seq = [*seq, cur]
        acc = norm(" ".join(w.text for w in seq))
        if acc != target and not target.startswith(acc + " "):
            break
        out.append((seq, acc))
        cur = None if acc == target else _next_right(words, cur)
    return out


def _below(words: list[Word], seq: list[Word], rest: str) -> list[list[Word]]:
    """The rest of a header on the next line down, under the first line's words."""
    b = box_of(seq)
    starts = [
        w
        for w in words
        if b.y1 <= w.box.cy and w.box.y0 - b.y1 <= b.h and w.box.x0 < b.x1 and b.x0 < w.box.x1
    ]
    return [s for w in starts for s, acc in _runs(words, w, rest) if acc == rest]


def _header(page: Page, column: str, top: float) -> list[_Head]:
    target = norm(column)
    words = [w for w in plain_words(page) if w.box.y1 <= top]
    seqs: dict[tuple[BBox, ...], list[Word]] = {}
    for w in words if target else ():
        for seq, acc in _runs(words, w, target):
            more: list[list[Word]] = (
                [[]] if acc == target else _below(words, seq, target[len(acc) + 1 :])
            )
            seqs |= {tuple(x.box for x in seq + m): seq + m for m in more}
    hits = [_Head(" ".join(w.text for w in s), box_of(s), box_of(s).cx) for s in seqs.values()]
    hits += [
        _Head(r.text, box_of(list(r.words)), r.start_x)
        for r in rotated_runs(list(page.words))
        if target and norm(r.text) == target and r.start_y <= top
    ]
    return hits


def _heads(page: Page, columns: Sequence[str], top: float) -> dict[str, _Head | str]:
    """Each column's header. One found twice (a title naming it) is the copy on the line of the
    headers found once; with none to settle it, or two on that line, it is refused."""
    hits = {c.strip(): _header(page, c, top) for c in columns}
    once = [h[0].box for h in hits.values() if len(h) == 1]
    lo, hi = min((b.y0 for b in once), default=0.0), max((b.y1 for b in once), default=0.0)
    out: dict[str, _Head | str] = {}
    for col, h in hits.items():
        on = [x for x in h if x.box.y0 < hi and lo < x.box.y1] if len(h) > 1 else h
        out[col] = on[0] if len(on) == 1 else HEADER_FOUND_TWICE if h else HEADER_NOT_FOUND
    return out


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


def _mark_cell(ctx: _Ctx, box: BBox) -> Got:
    inside = [m for m in ctx.marks if _inside(box, m.box)]
    if len(inside) != 1:
        return None, TWO_MARKS if inside else NO_MARK_AT_CELL, False, ()
    got = match_cell(ctx.image, inside[0], ctx.keys, ctx.cfg.band, ctx.cfg.near_edge)
    drawn = {k.wording for k in ctx.keys.keys if k.sig.glyph is None}
    if ctx.keys.drawn_incomplete and got.wording in drawn:  # B8: the drawn key misses a wording
        got = replace(got, wording=None, reason=KEY_INCOMPLETE)
    return got.wording, got.reason, got.near_miss, _evidence(got)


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


def _table(ctx: _Ctx, t: ReadTable, labels: Sequence[str]) -> list[CellMeaning]:
    verified = {r.label: _verified(r.label, labels) for r in t.rows}
    placed = place_labels(ctx.page, [v for v in verified.values() if v], ctx.cfg.wrap)
    top = min((b.y0 for b in placed.boxes.values()), default=-float("inf"))
    heads = _heads(ctx.page, t.columns, top)
    found = {c: h for c, h in heads.items() if isinstance(h, _Head)}
    tab = _Table(placed.boxes, _row_bands(placed.boxes), heads, _col_bands(found))
    out: list[CellMeaning] = []
    for r in t.rows:
        label = verified[r.label]
        why = ROW_NOT_A_CLASS if label is None else placed.refused.get(label)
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
    return tuple(c for t in tables for c in _table(ctx, t, labels))
