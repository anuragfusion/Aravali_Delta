"""A list of classes with no marks (ADR 0041): the page that names the lines, the page that lists the
classes, and where one class ends and the next begins. Pure: no IO, no model.

Read from the layout, never from reading order: a multi-column list interleaves in reading order
("Cable/Home Theater Construction Floor Laying ... Installation"), so each class is rebuilt inside its
own column. A class starts at a bullet or a printed code where the page has them; otherwise at a line
that sits a full line height below the one above (a wrapped name continues closer than that).
Nothing here decides a level: the list's own sentence is looked up in the wording table later.
"""

import re

from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.tables import ClassItem, ClassList, Finding

# VERIFY: the sentence that ties a list to its lines, as The Hartford words it (docs/verify.md, ADR 0041)
_SCOPE = re.compile(r"lines\s+for\s+all\s+business\s+classes", re.I)
_NEXT_PAGE = re.compile(r"next\s+page", re.I)
_CLAIM = re.compile(r"[^.]*\bbusiness\s+classes\b[^.]*\.?", re.I)  # its own sentence only
# VERIFY: a "vary by state" sentence on the list page conditions every class on it (docs/verify.md)
_CONDITION = re.compile(
    r"[^.]*\bvary\s+by\s+state\b[^.]*", re.I
)  # the period may be a separate fragment
_CODE = re.compile(r"^\d{4,6}$")  # a printed class code: it marks a start and is never kept
# VERIFY: a trailing "(Excl ...)" in a class label restricts the class; one in the corpus (CA)
# (docs/verify.md, ADR 0043)
_RESTRICTION = re.compile(r"^(?P<name>.+?)\s*\((?P<what>Excl\b[^)]*)\)$", re.I)
_BULLETS = frozenset({"•"})
_ROW = 3.0  # points: a marker this close vertically is on the name's line
_COLUMN = 4.0  # points: line starts this close horizontally are one column
_MIN_COLUMN = 4  # a column of a list has at least this many lines
_MARKER_GAP = 40.0  # points: a bullet or code at most this far left of a name marks it
_PROSE_SHARE = 0.4  # VERIFY: a fragment wider than this share of the page is prose, not a class
# VERIFY: a line starting within this many line heights of the last one continues it. Measured on the
# 17 Hartford guides without markers: a wrap at 0.87-0.98, a new class at 1.19-1.30 (docs/verify.md)
_WRAP = 1.1
_BLOCK_GAP = 1.6  # line heights: a larger gap ends a sentence's block in its column
_HEADER_REACH = 2.5  # line heights above the first class that are still the list's headers


def _flat(page: Page) -> list[Word]:
    return [w for w in page.words if w.rotation == 0.0 and w.text.strip()]


def _columns(words: list[Word]) -> list[list[Word]]:
    """Words grouped by where their line starts, each column top to bottom."""
    cols: list[list[Word]] = []
    for w in sorted(words, key=lambda w: w.box.x0):
        if cols and w.box.x0 - cols[-1][0].box.x0 <= _COLUMN:
            cols[-1].append(w)
        else:
            cols.append([w])
    return [sorted(c, key=lambda w: w.box.y0) for c in cols]


def _blocks(words: list[Word]) -> list[list[Word]]:
    """Consecutive lines of one column with no paragraph gap between them: a sentence's lines."""
    out: list[list[Word]] = []
    for col in _columns(words):
        out.append([col[0]])
        for w in col[1:]:
            if w.box.y0 - out[-1][-1].box.y0 > _BLOCK_GAP * w.box.h:
                out.append([w])
            else:
                out[-1].append(w)
    return out


def _text(words: list[Word]) -> str:
    return " ".join(" ".join(w.text for w in words).split())


def _scope(page: Page) -> tuple[str, tuple[str, ...]] | None:
    """The sentence naming the lines for all classes "on the next page", and the bold lines under it."""
    words = _flat(page)
    for block in _blocks([w for w in words if not w.bold]):
        sentence = _text(block)
        if _SCOPE.search(sentence) and _NEXT_PAGE.search(sentence):
            x0, bottom = block[0].box.x0, max(w.box.y1 for w in block)
            heads = [
                w for w in words if w.bold and abs(w.box.x0 - x0) <= _COLUMN and w.box.y0 > bottom
            ]
            return sentence, tuple(w.text.strip() for w in sorted(heads, key=lambda w: w.box.y0))
    return None


def _is_marker(w: Word) -> bool:
    t = w.text.strip()
    return t in _BULLETS or (w.bold and bool(_CODE.match(t)))


def _is_name(w: Word, page: Page, below: float) -> bool:
    t = w.text.strip()
    return not (
        w.bold
        or _is_marker(w)
        or t.startswith("*")  # a note ("* The Hartford has over 100 retail classes."), not a class
        or w.box.w > _PROSE_SHARE * page.width
        or w.box.y0 <= below
    )


def _starts(w: Word, last: Word, markers: list[Word]) -> bool:
    if markers:
        return any(
            abs(m.box.cy - w.box.cy) <= _ROW and 0 <= w.box.x0 - m.box.x1 <= _MARKER_GAP
            for m in markers
        )
    return w.box.y0 - last.box.y0 > _WRAP * w.box.h


def _separable(names: list[Word]) -> bool:
    """Without markers, a class can be told from a wrapped line only if the page shows a class gap at
    all: some line in a column starts more than `_WRAP` (and under two) line heights below the last."""
    return any(
        _WRAP * q.box.h < q.box.y0 - p.box.y0 < 2 * q.box.h
        for col in _columns(names)
        for p, q in zip(col, col[1:], strict=False)
    )


def _item(words: list[Word], page: int) -> ClassItem:
    box = words[0].box
    for w in words[1:]:
        box = box.union(w.box)
    printed = _text(words)
    m = _RESTRICTION.match(printed)
    if m is None:
        return ClassItem(printed, page, box)
    return ClassItem(m.group("name"), page, box, " ".join(m.group("what").split()), printed)


def _items(names: list[Word], markers: list[Word], page: int) -> tuple[list[ClassItem], list[Word]]:
    """The classes, and the words they were made of."""
    items: list[ClassItem] = []
    used: list[Word] = []
    for col in (c for c in _columns(names) if len(c) >= _MIN_COLUMN):
        current = [col[0]]
        for w in col[1:]:
            if _starts(w, current[-1], markers):
                items.append(_item(current, page))
                current = [w]
            else:
                current.append(w)
        items.append(_item(current, page))
        used += col
    return sorted(items, key=lambda i: (i.box.y0, i.box.x0)), used


def _consumed(words: list[Word], used: list[Word], markers: list[Word]) -> tuple[BBox, ...]:
    """The list's own words, its markers, and the bold headers within its reach (industry labels,
    column headers). A note or a footer outside them stays prose."""
    h = max(w.box.h for w in used)
    top = min(w.box.y0 for w in used) - _HEADER_REACH * h
    bottom = max(w.box.y1 for w in used) + h
    heads = [w for w in words if w.bold and top <= w.box.cy <= bottom]
    return tuple(w.box for w in (*used, *markers, *heads))


def _list(page: Page, scope_page: int, sentence: str, lobs: tuple[str, ...]) -> ClassList | str:
    """The list, or the code saying why it was not read."""
    words = _flat(page)
    claim = next(
        (w for w in sorted(words, key=lambda w: w.box.y0) if w.bold and _CLAIM.search(w.text)), None
    )
    if claim is None:
        return "class_list_no_claim"
    markers = [w for w in words if _is_marker(w)]
    names = [w for w in words if _is_name(w, page, claim.box.y1)]
    if not markers and not _separable(names):
        return "class_list_unsegmentable"  # merged names would be wrong classes; none is a gap
    items, used = _items(names, markers, page.number)
    if not items:
        return "class_list_empty"
    found = next((m for w in words if (m := _CONDITION.search(w.text))), None)
    said = _CLAIM.search(claim.text)
    assert said is not None  # the claim was chosen by this pattern
    return ClassList(
        page.number, " ".join(said.group(0).split()), scope_page, sentence, lobs,
        " ".join(found.group(0).split()) if found else None,
        tuple(items), _consumed(words, used, markers),
    )  # fmt: skip


def read_class_list(doc: ParsedDocument) -> tuple[ClassList | None, list[Finding]]:
    """The document's class list, or None. A scope sentence with no readable list after it is
    reported, never guessed at: no list means no rows, and a gap is the honest answer."""
    for page in doc.pages:
        scope = _scope(page)
        if scope is None:
            continue
        nxt = next((p for p in doc.pages if p.number == page.number + 1), None)
        found = (
            _list(nxt, page.number, *scope) if nxt is not None and scope[1] else "class_list_unread"
        )
        if isinstance(found, str):
            msg = "a sentence names lines for the classes on the next page, but no list was read"
            return None, [Finding("warn", found, msg, page.number)]
        return found, []
    return None, []
