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
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, Field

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


@dataclass(frozen=True)
class PageText:
    text: str
    tokens: frozenset[str]

    @classmethod
    def of(cls, page: Page) -> "PageText":
        words = sorted(
            (w for w in page.words if w.rotation == 0.0),
            key=lambda w: (round(w.box.y0 / 4), w.box.x0),
        )
        text = norm(" ".join(w.text for w in words))
        rotated = norm(" ".join(w.text for w in page.words if w.rotation != 0.0))
        return cls(text + " " + rotated, frozenset((text + " " + rotated).split()))

    def support(self, s: str) -> str:
        """'verbatim' if the string is on the page as printed, 'tokens' if every word of it is on the
        page but not together (a label that wraps across lines), '' if any word is not."""
        n = norm(s)
        if not n:
            return ""
        if n in self.text:
            return "verbatim"
        return "tokens" if all(t in self.tokens for t in n.split()) else ""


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


def _legend(reading: PageReading, pt: PageText, acc: _Acc) -> dict[str, str]:
    """normalised meaning or key -> the meaning as printed, only for meanings that really are on the page."""
    ok: dict[str, str] = {}
    for item in reading.legend:
        if pt.support(item.meaning):
            ok[norm(item.meaning)] = item.meaning
            # VERIFY: a value may be a single-character token of the key (docs/verify.md)
            words = norm(item.key).split()  # a value may be the key: "green square with P" -> "p"
            for alias in {norm(item.key), *words[:1], *(w for w in words if len(w) == 1)}:
                if alias:
                    ok.setdefault(alias, item.meaning)
        else:
            acc.bad.append(Rejected(f"legend: {item.meaning}", "meaning is not on the page"))
    return ok


def _table(t: ReadTable, pt: PageText, legend: dict[str, str], acc: _Acc) -> None:
    cols = [(c, pt.support(c)) for c in t.columns]
    for c, s in cols:
        if not s:
            acc.bad.append(Rejected(f"column: {c}", "header is not on the page"))
    for row in t.rows:
        rs = pt.support(row.label)
        if not rs:
            acc.bad.append(Rejected(f"row: {row.label}", "label is not on the page"))
            continue
        # VERIFY: one value fewer than columns means the label was listed as a column (docs/verify.md)
        use = cols[1:] if len(row.values) == len(cols) - 1 else cols  # label listed as a column
        if len(row.values) != len(use):
            acc.bad.append(
                Rejected(f"row: {row.label}", f"{len(row.values)} values for {len(cols)} columns")
            )
            continue
        for (col, cs), val in zip(use, row.values, strict=True):
            if val is None or not val.strip() or not cs:
                continue
            meaning = legend.get(norm(val))
            if meaning is None:
                acc.bad.append(
                    Rejected(
                        f"{row.label} / {col}", f"value {val!r} is not a legend meaning on the page"
                    )
                )
                continue
            head = f"{t.title} - " if t.title else ""
            acc.out.append(
                ReadStatement(
                    f"{head}{row.label} - {col}: {meaning}.",
                    row.label,
                    col,
                    meaning,
                    _weaker(rs, cs),
                )
            )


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
