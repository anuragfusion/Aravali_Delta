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

from pydantic import BaseModel, Field

from core.chunking.vision_checks import repeated_labels
from core.models.blocks import Page
from core.models.tables import Finding

SYSTEM = (
    "You read one page of an insurance carrier's appetite guide from its image and return JSON only. "
    "Copy every label EXACTLY as printed (rows, columns, list headings, list items, legend wording). "
    "A table cell holds a symbol, colour, icon or letter; its value is the legend wording for it. "
    "Leave a cell null when it is blank: never infer. Never invent a row, a column or a meaning. "
    "Return: legend (key: what the symbol or colour looks like, meaning: the printed wording); tables "
    "(title, columns, rows of label and one value per column, in column order); lists (section, "
    "heading, items) for bulleted or dashed lists such as 'Target classes' or 'Ineligible'. "
    "Include footnote markers (*, **) as part of a value only if the legend defines them. "
    "Use EXACTLY this JSON shape and no other (every row is an object with only label and values, "
    "never an object keyed by column names): "
    '{"legend": [{"key": "green square", "meaning": "Preferred"}], '
    '"tables": [{"title": "", "columns": ["GL", "WC"], '
    '"rows": [{"label": "Roofing", "values": ["Preferred", null]}]}], '
    '"lists": [{"section": "", "heading": "Target classes", "items": ["Bakeries"]}]}'
)


class LegendItem(BaseModel):
    key: str
    meaning: str


class ReadRow(BaseModel):
    label: str
    values: list[str | None]


class ReadTable(BaseModel):
    title: str = ""
    columns: list[str]
    rows: list[ReadRow]


class ReadList(BaseModel):
    section: str = ""
    heading: str
    items: list[str]


class PageReading(BaseModel):
    legend: list[LegendItem] = Field(default_factory=list)
    tables: list[ReadTable] = Field(default_factory=list)
    lists: list[ReadList] = Field(default_factory=list)


class Extractor(Protocol):
    async def llm_extract(
        self,
        system: str,
        data_text: str,
        schema: type[PageReading],
        scope: Any,
        images: tuple[bytes, ...] = (),
    ) -> PageReading: ...


async def read_page(gateway: Extractor, png: bytes, scope: Any) -> PageReading:
    """One model call per page. Schema-validated by the gateway or rejected, never repaired."""
    return await gateway.llm_extract(
        SYSTEM, "Read the table or lists on the attached page.", PageReading, scope, images=(png,)
    )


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


@dataclass(frozen=True)
class Rejected:
    what: str
    reason: str


@dataclass(frozen=True)
class VisionResult:
    statements: tuple[ReadStatement, ...]
    rejected: tuple[Rejected, ...]
    findings: tuple[Finding, ...]
    needs_review: bool = True  # always: a label can be proved, a symbol's reading cannot


@dataclass
class _Acc:
    out: list[ReadStatement] = field(default_factory=list)
    bad: list[Rejected] = field(default_factory=list)
    notes: list[Finding] = field(default_factory=list)


def _weaker(*basis: str) -> str:
    return "tokens" if "tokens" in basis else "verbatim"


@dataclass
class _Legend:
    values: dict[str, str] = field(default_factory=dict)  # normalised key or meaning -> meaning
    marks: dict[str, str] = field(default_factory=dict)  # "**" -> what the footnote says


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


def _cell(t: ReadTable, row: ReadRow, col: str, val: str, legend: _Legend) -> ReadStatement | None:
    """One non-blank cell as a statement, or None if its value is not a legend entry. A footnote
    marker stays with the value: "C**" is not the same statement as "C"."""
    found = _STARS.match(val.strip())
    base, stars = (found.group(1), found.group(2)) if found else (val, "")
    meaning = legend.values.get(norm(base))
    if meaning is None:
        return None
    value = f"{meaning} ({legend.marks.get(stars, stars)})" if stars else meaning
    head = f"{t.title} - " if t.title else ""
    return ReadStatement(f"{head}{row.label} - {col}: {value}.", row.label, col, value, "")


def _labels_are_columns(t: ReadTable) -> bool:
    """True if the model listed the label as the first column, decided by the TABLE: more rows are
    one value short than are full width. Then a short row maps to the columns after the first. In
    any other table one short row is a dropped cell and is rejected, never shifted onto the wrong
    columns. A tie is not a shape."""
    # VERIFY: a table where most rows are one value short lists its label as a column (docs/verify.md)
    shapes = Counter(len(r.values) for r in t.rows)
    return shapes[len(t.columns) - 1] > shapes[len(t.columns)]


def _table(t: ReadTable, pt: PageText, legend: _Legend, acc: _Acc) -> None:
    cols = [(c, pt.support(c)) for c in t.columns]
    for c, s in cols:
        if not s:
            acc.bad.append(Rejected(f"column: {c}", "header is not on the page"))
    short = cols[1:] if _labels_are_columns(t) else None  # what a one-short row maps to
    for row in t.rows:
        rs = pt.support(row.label)
        if not rs:
            acc.bad.append(Rejected(f"row: {row.label}", "label is not on the page"))
            continue
        use = cols if len(row.values) == len(cols) else short
        if use is None or len(row.values) != len(use):
            acc.bad.append(
                Rejected(f"row: {row.label}", f"{len(row.values)} values for {len(cols)} columns")
            )
            continue
        for (col, cs), val in zip(use, row.values, strict=True):
            if val is None or not val.strip() or not cs:
                continue
            st = _cell(t, row, col, val, legend)
            if st is None:
                msg = f"value {val!r} is not a legend meaning on the page"
                acc.bad.append(Rejected(f"{row.label} / {col}", msg))
            else:
                acc.out.append(replace(st, basis=_weaker(rs, cs)))


def _list(lst: ReadList, pt: PageText, acc: _Acc) -> None:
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
                f"{head}{lst.heading}: {item}.", item, lst.heading, "listed", _weaker(hs, s)
            )
        )


def check_reading(reading: PageReading, page: Page) -> VisionResult:
    """Keep only what the page itself backs up; say what was dropped and why."""
    pt, acc = PageText.of(page), _Acc()
    legend = _legend(reading, pt, acc)
    for t in reading.tables:
        again = repeated_labels(norm(r.label) for r in t.rows)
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
        _table(t, pt, legend, acc)
    for lst in reading.lists:
        _list(lst, pt, acc)
    if acc.bad:
        acc.notes.append(
            Finding(
                "warn",
                "vision_rejected",
                f"{len(acc.bad)} things the model named are not on the page and were dropped",
                page.number,
            )
        )
    if not acc.out:
        acc.notes.append(
            Finding(
                "warn",
                "vision_nothing_verified",
                "the model read nothing that the page text backs up",
                page.number,
            )
        )
    return VisionResult(tuple(acc.out), tuple(acc.bad), tuple(acc.notes))
