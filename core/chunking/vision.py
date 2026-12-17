"""PROTOTYPE: read a rendered page with a vision model, then check what it says in code (ADR 0018).

For the layouts the deterministic reader has no style for (icon matrices, bullet cards, lists inside
tables). The model sees the page image and returns a fixed JSON shape: a legend, tables of rows and
values, and lists of items. It is untrusted data (invariant 12): it may name rows, columns, values
and items, and NOTHING else (no tenant, authority, scope or state), and everything it names must be
found in the page's own extracted text. A label that is not on the page is a hallucination and is
rejected, whatever the model says about it.

What this cannot check: that a cell's VALUE (a colour, an icon) is the one the page shows. Code can
prove a label is real, not that a symbol was read correctly. So every statement from here is
`needs_review` and is never written live without a person or a deterministic agreement (see ADR 0018).
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from core.chunking.vision_checks import repeated_labels
from core.chunking.vision_schema import (  # noqa: F401 - re-exported: callers import them from here
    SYSTEM,
    LegendItem,
    PageReading,
    ReadList,
    ReadRow,
    ReadTable,
    Unmapped,
)
from core.models.blocks import Page
from core.models.tables import Finding


class Extractor(Protocol):
    async def llm_extract_page(
        self,
        system: str,
        data_text: str,
        schema: type[PageReading],
        scope: Any,
        images: tuple[bytes, ...] = (),
    ) -> PageReading: ...


# VERIFY: a label that starts with one of these qualifies the segment beside it (Chubb 2026 p2 "Oil and
# Gas | except Pipeline Operations"); not confirmed for any other carrier (docs/verify.md, ADR 0036)
QUALIFIERS = ("except", "excluding")


def qualified_label(section: str, label: str) -> str:
    """The class a row stands for. 'except Pipeline Operations' means nothing without the segment it
    qualifies, so only then is the segment part of the label; an ordinary label is left as it is.
    (Moved from statements.py with the pattern readers, ADR 0056.)"""
    first = label.split(" ", 1)[0].lower().rstrip(":,")
    return f"{section} {label}" if section and first in QUALIFIERS else label


_ASK = "Read the table or lists on the attached page."


def reading_order_text(page: Page) -> str:
    """The page's own words in reading order, as printed (not normalised): the `text + image` variant."""
    words = sorted(
        (w for w in page.words if w.rotation == 0.0), key=lambda w: (round(w.box.y0 / 4), w.box.x0)
    )
    return " ".join(w.text for w in words)


async def read_page(
    gateway: Extractor, png: bytes | None, scope: Any, page_text: str | None = None
) -> PageReading:
    """One model call per page. Schema-validated by the gateway or rejected, never repaired.
    `page_text` (the parsed words) goes in as more delimited data, never as instructions; it may be
    wrong, and what the model returns is checked against it in code either way."""
    ask = (
        _ASK
        if page_text is None
        else f"{_ASK}\nThe page's extracted text follows (it may be wrong):\n{page_text}"
    )
    images = () if png is None else (png,)  # no image: a model that cannot see reads the text only
    return await gateway.llm_extract_page(SYSTEM, ask, PageReading, scope, images)


# ---- verification: every label must be on the page -----------------------------------------------
_DASHES = str.maketrans({"–": "-", "—": "-", "−": "-", "’": "'", "‘": "'", "“": '"', "”": '"'})
_KEEP = re.compile(r"[^a-z0-9 ]+")


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_DASHES).lower()
    return " ".join(_KEEP.sub(" ", t).split())


# a wrapped label can have a few other cells between its lines, not a page of them
_WRAP_GAP = 40  # VERIFY: wrapped labels fit in 40 words of reading order (docs/verify.md)


@dataclass(frozen=True)
class PageText:
    text: str
    seq: tuple[str, ...]  # the page's words in reading order

    @classmethod
    def of(cls, page: Page) -> "PageText":
        words = sorted(
            (w for w in page.words if w.rotation == 0.0),
            key=lambda w: (round(w.box.y0 / 4), w.box.x0),
        )
        rotated = [w for w in page.words if w.rotation != 0.0]
        text = norm(" ".join(w.text for w in words) + " " + " ".join(w.text for w in rotated))
        return cls(text, tuple(text.split()))

    def support(self, s: str) -> str:
        """'verbatim' if the string is on the page as printed (whole words), 'tokens' if its words
        appear in the same order within a short span (a label that wraps across lines), '' if not.
        A string whose words are scattered or reversed is not on the page."""
        n = norm(s)
        if not n:
            return ""
        if f" {n} " in f" {self.text} ":
            return "verbatim"
        return "tokens" if self._in_order(n.split()) else ""

    def _in_order(self, tokens: list[str]) -> bool:
        for start, word in enumerate(self.seq):
            if word != tokens[0]:
                continue
            at = start
            for token in tokens[1:]:
                nxt = next(
                    (
                        i
                        for i in range(at + 1, min(at + 1 + _WRAP_GAP, len(self.seq)))
                        if self.seq[i] == token
                    ),
                    None,
                )
                if nxt is None:
                    break
                at = nxt
            else:
                return True
        return False


@dataclass(frozen=True)
class ReadStatement:
    text: str
    row: str
    column: str
    value: str
    basis: str  # the weakest support among its labels: 'verbatim' or 'tokens'
    kind: str = "cell"  # 'cell' (a table), 'listed' (a class list), 'condition' (a requirement)


@dataclass(frozen=True)
class Rejected:
    what: str
    reason: str


@dataclass(frozen=True)
class UnmappedCell:
    """A mark the page shows that its legend does not name. Not a statement, not a blank cell: the
    first thing a person is asked about (ADR 0028 review queue)."""

    row: str
    column: str
    description: str


@dataclass(frozen=True)
class VisionResult:
    statements: tuple[ReadStatement, ...]
    rejected: tuple[Rejected, ...]
    findings: tuple[Finding, ...]
    needs_review: bool = True  # always: a label can be proved, a symbol's reading cannot
    unmapped: tuple[UnmappedCell, ...] = ()
    legend_missing: bool = False  # cells to map and no legend on this page that the page text backs


def _weaker(*basis: str) -> str:
    return "tokens" if "tokens" in basis else "verbatim"


@dataclass
class _Legend:
    values: dict[str, str] = field(default_factory=dict)  # normalised key or meaning -> meaning
    marks: dict[str, str] = field(default_factory=dict)  # "**" -> what the footnote says


@dataclass
class _Acc:
    out: list[ReadStatement] = field(default_factory=list)
    bad: list[Rejected] = field(default_factory=list)
    unmapped: list[UnmappedCell] = field(default_factory=list)
    legend: _Legend = field(default_factory=_Legend)
    notes: list[Finding] = field(default_factory=list)


_STARS = re.compile(r"^(.*?)\s*(\*+)$")


def _legend(reading: PageReading, pt: PageText, acc: _Acc) -> _Legend:
    """Only meanings that are really on the page. A value may be written as the meaning, the whole
    key, or (for a descriptive key such as "green square with P") its single character. A name
    that two entries would claim is dropped, so such a value is rejected rather than guessed."""
    out = _Legend()
    whole: dict[str, set[str]] = {}
    token: dict[str, set[str]] = {}
    for item in reading.legend:
        if not pt.support(item.meaning):
            acc.bad.append(Rejected(f"legend: {item.meaning}", "meaning is not on the page"))
        elif item.key.strip() and set(item.key.strip()) == {"*"}:
            out.marks[item.key.strip()] = item.meaning  # VERIFY: a key of only stars is a footnote
        else:
            out.values[norm(item.meaning)] = item.meaning
            whole.setdefault(norm(item.key), set()).add(item.meaning)
            # VERIFY: a value may be a single-character token of the key (docs/verify.md)
            for w in (w for w in norm(item.key).split() if len(w) == 1):
                token.setdefault(w, set()).add(item.meaning)
    for claims in (whole, {k: v for k, v in token.items() if k not in whole}):
        for alias, meanings in claims.items():  # a whole key outranks a token of another key
            if alias and alias not in out.values and len(meanings) == 1:
                out.values[alias] = next(iter(meanings))
    return out


def _mark(val: str, legend: _Legend) -> str | None:
    """One mark as its legend wording, or None if it is not a legend entry. A footnote marker stays
    with the value: "C**" is not the same statement as "C"."""
    found = _STARS.match(val.strip())
    base, stars = (found.group(1), found.group(2)) if found else (val, "")
    meaning = legend.values.get(norm(base))
    if meaning is None:
        return None
    return f"{meaning} ({legend.marks.get(stars, stars)})" if stars else meaning


def _cell(
    t: ReadTable, row: ReadRow, col: str, val: str | list[str], legend: _Legend
) -> ReadStatement | None:
    """One non-blank cell as a statement, or None if ANY of its marks is not a legend entry (never
    half a cell). Several marks are kept, in order, joined by ' / '; code does not choose among them."""
    marks = [val] if isinstance(val, str) else val
    meanings = [_mark(m, legend) for m in marks]
    if not meanings or None in meanings:
        return None
    value = " / ".join(m for m in meanings if m)
    head = " - ".join(x for x in (t.title, " > ".join(row.group)) if x)
    head = f"{head} - " if head else ""
    cls = qualified_label(" > ".join(row.group), row.label)
    return ReadStatement(f"{head}{row.label} - {col}: {value}.", cls, col, value, "")


def _labels_are_columns(t: ReadTable) -> bool:
    """True if the model listed the label as the first column, decided by the TABLE: more rows are
    one value short than are full width. Then a short row maps to the columns after the first. In
    any other table one short row is a dropped cell and is rejected, never shifted onto the wrong
    columns. A tie is not a shape."""
    # VERIFY: a table where most rows are one value short lists its label as a column (docs/verify.md)
    shapes = Counter(len(r.values) for r in t.rows)
    return shapes[len(t.columns) - 1] > shapes[len(t.columns)]


def _name(row: ReadRow) -> str:
    return " > ".join([*row.group, row.label])


def _table(t: ReadTable, pt: PageText, acc: _Acc) -> None:
    cols = [(c, pt.support(c)) for c in t.columns]
    for c, s in cols:
        if not s:
            acc.bad.append(Rejected(f"column: {c}", "header is not on the page"))
    short = cols[1:] if _labels_are_columns(t) else None  # what a one-short row maps to
    for row in t.rows:
        sup = [pt.support(x) for x in (*row.group, row.label)]
        gone = [x for x, v in zip((*row.group, row.label), sup, strict=True) if not v]
        if gone:
            acc.bad.append(Rejected(f"row: {_name(row)}", f"label {gone[0]!r} is not on the page"))
            continue
        rs = _weaker(*sup)
        use = cols if len(row.values) == len(cols) else short
        if use is None or len(row.values) != len(use):
            acc.bad.append(
                Rejected(f"row: {_name(row)}", f"{len(row.values)} values for {len(cols)} columns")
            )
            continue
        for (col, cs), val in zip(use, row.values, strict=True):
            _one_cell(t, row, (col, cs, rs), val, acc)


def _one_cell(t: ReadTable, row: ReadRow, at: tuple[str, str, str], val: Any, acc: _Acc) -> None:
    col, cs, rs = at
    if isinstance(val, Unmapped):
        acc.unmapped.append(UnmappedCell(_name(row), col, val.unmapped))
        return
    if val is None or not (val.strip() if isinstance(val, str) else val) or not cs:
        return
    st = _cell(t, row, col, val, acc.legend)
    if st is None:
        msg = f"value {val!r} is not a legend meaning on the page"
        acc.bad.append(Rejected(f"{_name(row)} / {col}", msg))
    else:
        acc.out.append(replace(st, basis=_weaker(rs, cs)))


def _list(lst: ReadList, pt: PageText, acc: _Acc, kind: str = "listed") -> None:
    hs = pt.support(lst.heading)
    if not hs:
        acc.bad.append(Rejected(f"list: {lst.heading}", "heading is not on the page"))
        return
    for item in lst.items:
        s = pt.support(item)
        if not s:
            acc.bad.append(Rejected(f"{lst.heading}: {item}", "item is not on the page"))
            continue
        head = f"{lst.section} - " if lst.section else ""
        acc.out.append(
            ReadStatement(
                f"{head}{lst.heading}: {item}.", item, lst.heading, "listed", _weaker(hs, s), kind
            )
        )


def _no_legend(page: int) -> Finding:
    msg = "cells to map, and no legend on this page that the page text backs up"
    return Finding("warn", "vision_legend_missing", msg, page)


def _has_marks(reading: PageReading) -> bool:
    return any(
        v is not None and not isinstance(v, Unmapped) and (v.strip() if isinstance(v, str) else v)
        for t in reading.tables
        for r in t.rows
        for v in r.values
    )


def check_reading(reading: PageReading, page: Page) -> VisionResult:
    """Keep only what the page itself backs up; say what was dropped and why."""
    pt, acc = PageText.of(page), _Acc()
    acc.legend = legend = _legend(reading, pt, acc)
    for t in reading.tables:
        again = repeated_labels(norm(_name(r)) for r in t.rows)
        if again:
            acc.bad.append(Rejected(f"table: {t.title}", f"row labels repeat: {', '.join(again)}"))
            acc.notes.append(
                Finding(
                    "warn",
                    "vision_repeated_rows",
                    f"table {t.title!r} dropped: a repeated row label is a heading read as a row",
                    page.number,
                )
            )
            continue
        _table(t, pt, acc)
    for lst in reading.lists:
        _list(lst, pt, acc)
    for lst in reading.conditions:
        _list(lst, pt, acc, "condition")
    if acc.bad:
        acc.notes.append(
            Finding(
                "warn",
                "vision_rejected",
                f"{len(acc.bad)} things the model named are not on the page and were dropped",
                page.number,
            )
        )
    missing = not legend.values and _has_marks(reading)
    if missing:
        acc.notes.append(_no_legend(page.number))
    if not acc.out:
        acc.notes.append(
            Finding(
                "warn",
                "vision_nothing_verified",
                "the model read nothing that the page text backs up",
                page.number,
            )
        )
    return VisionResult(
        tuple(acc.out), tuple(acc.bad), tuple(acc.notes), True, tuple(acc.unmapped), missing
    )
