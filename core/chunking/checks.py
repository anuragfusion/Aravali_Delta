"""Reconciliation: does what we rebuilt account for everything the page drew and said?

A table that fails an `error` check is quarantined and indexes nothing. These checks exist because
a mis-parse is silent: a wrong "writes this class" looks exactly like a right one.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.chunking.legend import entry_for
from core.models.blocks import Page, Word
from core.models.ingest import IncomingChunk
from core.models.tables import Finding, Matrix, PageAccount, ParseReport
from core.parsing.prose import is_level

MIN_COVERAGE = 0.9  # below this, text in the table was not given a role: a warning, with the text
_SAMPLE = 6
_ALNUM = re.compile(r"[0-9a-z]+")
_PART_MIN = 4  # a shorter run must equal a whole token: "ny" is inside "company"


def _in_region(m: Matrix, page: Page) -> list[Word]:
    return [
        w
        for w in page.words
        if m.box.x0 <= w.box.cx <= m.box.x1 and m.box.y0 <= w.box.cy <= m.box.y1
    ]


def _legend_words(m: Matrix, page: Page) -> set[Word]:
    boxes = m.legend.text_boxes if m.legend else ()
    return {w for w in page.words if any(w.box.overlaps(b) for b in boxes)}


def _err(m: Matrix, code: str, message: str) -> Finding:
    return Finding("error", code, message, m.page)


def _legend_findings(m: Matrix) -> list[Finding]:
    out: list[Finding] = []
    if m.legend is None:
        out.append(
            _err(m, "no_legend", "a symbol-coded table has no legend, so no colour has a meaning")
        )
    elif m.legend_page != m.page:
        out.append(
            Finding(
                "info", "legend_from_other_page", f"legend taken from page {m.legend_page}", m.page
            )
        )
    missing = Counter(
        c.mark.colour or c.mark.symbol for c in m.cells if entry_for(m.legend, c.mark) is None
    )
    for key, n in sorted(missing.items()):
        what = (
            f"colour #{key}"
            if len(key) == 6 and all(ch in "0123456789abcdef" for ch in key)
            else f"symbol {key!r}"
        )
        out.append(
            _err(m, "colour_without_meaning", f"{n} marks of {what} are not in the legend or key")
        )
    if any("unexplained glyph" in mod for c in m.cells for mod in c.modifiers):
        out.append(_err(m, "unexplained_glyph", "a symbol on a mark has no entry in the legend"))
    used = {mod for c in m.cells for mod in c.modifiers}
    # Once the rendered page has been read too, an unused glyph most likely means there really are
    # none on this page, so it is information. Without the render it may be an unread image: warn.
    seen_render = any(f.code == "render_checked" for f in m.findings)
    for glyph, label in m.legend.glyphs if m.legend else ():
        if label not in used:
            out.append(
                Finding(
                    "info" if seen_render else "warn",
                    "legend_glyph_unused",
                    f"legend defines '{glyph}' ({label}) but no cell carries it"
                    + (
                        ""
                        if seen_render
                        else "; if the guide draws it as an image, those cells lack that flag"
                    ),
                    m.page,
                )
            )
    return out


def _mark_findings(m: Matrix, all_marks: int, swatches: int) -> list[Finding]:
    """Every coloured shape on the page is a legend swatch, a cell, or accounted for as stray."""
    out: list[Finding] = []
    placed = len(m.cells) + len(m.stray_marks)
    if all_marks != swatches + placed:
        out.append(
            _err(
                m,
                "mark_accounting",
                f"{all_marks} marks on the page, {swatches} legend + {placed} placed",
            )
        )
    inside = [
        x
        for x in m.stray_marks
        if m.box.x0 <= x.box.cx <= m.box.x1 and m.box.y0 <= x.box.cy <= m.box.y1
    ]
    if inside:
        out.append(
            _err(
                m,
                "mark_in_occupied_cell",
                f"{len(inside)} marks sit inside the table but in no cell, or in a cell that already has one",
            )
        )
    elif m.stray_marks:
        out.append(
            Finding(
                "info",
                "decorative_marks",
                f"{len(m.stray_marks)} coloured shapes outside the table were ignored",
                m.page,
            )
        )
    return out


def _label_findings(m: Matrix) -> list[Finding]:
    out: list[Finding] = []
    if any(r.label == "" for r in m.rows):
        out.append(
            _err(m, "row_without_label", f"{sum(r.label == '' for r in m.rows)} rows have no label")
        )
    if any(m.columns[i] == "" for i in {c.col for c in m.cells}):
        out.append(_err(m, "column_without_header", "a column that holds marks has no header"))
    heads = [h for h in m.columns if h]
    if len(heads) != len(set(heads)):
        out.append(
            _err(
                m,
                "duplicate_column_header",
                "two columns share a header, so a statement would be ambiguous",
            )
        )
    return out


def check_matrix(
    m: Matrix,
    page: Page,
    all_marks: int,
    legend_swatches: int,
    boiler: frozenset[str] = frozenset(),
) -> float:
    """Append findings to `m` and return its text coverage (0..1)."""
    m.findings.extend(
        _legend_findings(m) + _mark_findings(m, all_marks, legend_swatches) + _label_findings(m)
    )
    return _coverage(m, page, boiler)


def _coverage(m: Matrix, page: Page, boiler: frozenset[str]) -> float:
    skip = _legend_words(m, page)
    inside = [w for w in _in_region(m, page) if w not in skip and w.text.strip() not in boiler]
    got = set(m.accounted)
    missed = [w for w in inside if w not in got]
    ratio = 1.0 if not inside else 1 - len(missed) / len(inside)
    if ratio < MIN_COVERAGE or missed:
        sample = "; ".join(w.text[:30] for w in missed[:_SAMPLE])
        sev = "warn"
        m.findings.append(
            Finding(
                sev,
                "unaccounted_text",
                f"{len(missed)} text runs in the table were not given a role: {sample}",
                m.page,
            )
        )
    return ratio


def page_findings(page: Page) -> list[Finding]:
    """A page with no extractable text is a scan or an image: this parser cannot read it."""
    if len(page.words) < 5:
        return [
            Finding(
                "warn",
                "page_without_text",
                "no extractable text: a scan or an image needs OCR",
                page.number,
            )
        ]
    return []


@dataclass(frozen=True)
class _PageView:
    read: frozenset[Word]  # inside a table the reader read, or its legend
    held: frozenset[Word]  # inside a quarantined table, or its legend
    tokens: frozenset[str]  # whole tokens of the live chunks cited to the page
    joined: str  # the same chunks with everything but letters and digits removed
    furniture: frozenset[Word]  # the runs the chunker left out of this page as furniture


def _squash(text: str) -> str:
    return "".join(_ALNUM.findall(text.lower()))


def _view(
    page: Page,
    matrices: Sequence[Matrix],
    chunks: Sequence[IncomingChunk],
    furniture: frozenset[Word],
) -> _PageView:
    read: set[Word] = set()
    held: set[Word] = set()
    for m in (m for m in matrices if m.page == page.number):
        (held if m.is_quarantined else read).update(_in_region(m, page), _legend_words(m, page))
    live = [c for c in chunks if not c.is_quarantined]
    # A chunk never spans a page break, but a heading at the foot of a page names the next page's
    # chunk, so the next page's headings count too.
    texts = [f"{c.display_path} {c.text}" for c in live if c.page_start == page.number]
    texts += [c.display_path for c in live if c.page_start == page.number + 1]
    tokens = frozenset(t for x in texts for t in _ALNUM.findall(x.lower()))
    joined = "|".join(map(_squash, texts))
    return _PageView(frozenset(read), frozenset(held), tokens, joined, furniture)


def _outcome(w: Word, key: str, v: _PageView) -> str:
    if w in v.read:
        return "in_table"
    if w in v.held:
        return "quarantined"
    if key in v.tokens or (len(key) >= _PART_MIN and key in v.joined):
        return "in_chunk"
    if w in v.furniture:
        return "furniture"
    return "unaccounted" if is_level(w) else "rotated"  # slanted type on a level line is prose's


def account_words(
    pages: Sequence[Page],
    matrices: Sequence[Matrix],
    chunks: Sequence[IncomingChunk],
    furniture: Mapping[int, frozenset[Word]],
) -> tuple[PageAccount, ...]:
    """Where every run of text went, page by page: the chunker's loss as a number. Read-only and
    pure; it takes pages and matrices rather than the analysis, which imports this module.
    `furniture` is the chunker's own (`core.chunking.chunk.furniture`)."""
    out = []
    for page in pages:
        v = _view(page, matrices, chunks, furniture.get(page.number, frozenset()))
        n: Counter[str] = Counter()
        lost: list[str] = []
        for w in page.words:
            key = _squash(w.text)
            if not key:  # a bullet, a rule or a lone symbol carries no word
                continue
            kind = _outcome(w, key, v)
            n[kind] += 1
            if kind == "unaccounted" and len(lost) < _SAMPLE:
                lost.append(w.text[:30])
        out.append(
            PageAccount(page.number, sum(n.values()), n["in_table"], n["quarantined"],
                        n["in_chunk"], n["furniture"], n["rotated"], n["unaccounted"], tuple(lost))
        )  # fmt: skip
    return tuple(out)


def summarise(
    pages: int,
    matrices: list[Matrix],
    coverages: list[float],
    statements: int,
    extra: list[Finding],
) -> ParseReport:
    findings = [*extra, *(f for m in matrices for f in m.findings)]
    cov = sum(coverages) / len(coverages) if coverages else 1.0
    return ParseReport(
        pages,
        len(matrices),
        sum(m.is_quarantined for m in matrices),
        statements,
        cov,
        tuple(findings),
    )
