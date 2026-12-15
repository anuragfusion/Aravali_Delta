"""A whole parsed document -> matrices, statements and a report. Pure: no IO, no model."""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from core.chunking.cell_text import unread_cells
from core.chunking.checks import check_matrix, page_findings, summarise
from core.chunking.class_list import read_class_list
from core.chunking.legend import find_marks_and_legend, legend_for
from core.chunking.marks import bullet_marks, glyph_marks, group_marks, symbol_marks
from core.chunking.matrix import build_matrix
from core.chunking.render import PageImage, read_fills, verify_render
from core.chunking.statements import linearise
from core.models.blocks import Page, ParsedDocument
from core.models.tables import ClassList, Finding, Legend, Mark, Matrix, ParseReport, Statement
from core.parsing.furniture import number_shape


@dataclass(frozen=True)
class _Built:
    matrix: Matrix
    page: Page
    all_marks: int
    swatches: int


@dataclass(frozen=True)
class Analysis:
    matrices: tuple[Matrix, ...]
    statements: tuple[tuple[Matrix, tuple[Statement, ...]], ...]
    report: ParseReport
    class_list: ClassList | None = None  # a list with no marks (ADR 0041)


# Text on at least this share of pages (and 3+) repeats. Which of it is page furniture depends on
# where it sits on each page (core/parsing/furniture.py, parser plan F5).
BOILERPLATE_SHARE = 0.4


def _recurring(doc: ParsedDocument, shape: Callable[[str], str]) -> frozenset[str]:
    seen: Counter[str] = Counter()
    for page in doc.pages:
        seen.update({shape(w.text) for w in page.words})
    floor = max(3, int(BOILERPLATE_SHARE * len(doc.pages)))
    return frozenset(t for t, n in seen.items() if n >= floor)


def boilerplate(doc: ParsedDocument) -> frozenset[str]:
    return _recurring(doc, str.strip)


def numbered_boilerplate(doc: ParsedDocument) -> frozenset[str]:
    """The same with numbers masked ('Page 7 of 25' -> 'Page # of #'): a footer whose page number
    changes on every page still repeats."""
    return _recurring(doc, number_shape)


CARRY_TOL = 3.0  # points: a continuation page's columns sit where the previous page's did


def _continues(prev: Matrix | None, m: Matrix) -> bool:
    """`m` is on the page after `prev`, with its columns where `prev`'s were."""
    return (
        prev is not None
        and prev.page == m.page - 1
        and len(prev.col_x) == len(m.col_x)
        and all(abs(a - b) <= CARRY_TOL for a, b in zip(prev.col_x, m.col_x, strict=True))
    )


def carry_headers(matrices: list[Matrix]) -> list[Matrix]:
    """A table that runs over several pages repeats its header on none, some or all of them. A page
    with no header at all, whose columns line up with the previous page's, inherits it."""
    out: list[Matrix] = []
    for m in matrices:
        prev = out[-1] if out else None
        out.append(_carry(prev, m) if prev is not None and _continues(prev, m) else m)
    return out


def _carry(prev: Matrix, m: Matrix) -> Matrix:
    """A continuation page takes the header it does not print; and the title it does not print, when it
    prints only the header row again (ADR 0061)."""
    if not any(m.columns):
        m = replace(m, columns=prev.columns, caption=m.caption or prev.caption)
        m.findings.append(
            Finding("info", "header_carried", f"header carried from page {prev.page}", m.page)
        )
    elif not m.caption and prev.caption:
        m = replace(m, caption=prev.caption)
        m.findings.append(
            Finding("info", "caption_carried", f"caption carried from page {prev.page}", m.page)
        )
    return m


def carry_segments(matrices: list[Matrix]) -> list[Matrix]:
    """A headed segment column prints a group's name once (ADR 0059). On the next page, columns aligned,
    a headed column with no name in it continues the previous page's last group."""
    out: list[Matrix] = []
    for m in matrices:
        prev = out[-1] if out else None
        empty = m.segment_header and not any(r.section for r in m.rows)
        if prev is not None and empty and prev.segment_header and prev.rows and _continues(prev, m):
            name = prev.rows[-1].section
            if name:
                m = replace(m, rows=tuple(replace(r, section=name) for r in m.rows))
                m.findings.append(
                    Finding(
                        "info", "segment_carried", f"segment carried from page {prev.page}", m.page
                    )
                )
        out.append(m)
    return out


@dataclass(frozen=True)
class _PageMarks:
    page: Page
    legend: Legend | None  # the legend that applies here, possibly from an earlier page
    marks: list[Mark]  # everything that could be a grid mark, legend swatches excluded
    total: int  # coloured shapes, glyphs and key symbols seen on the page
    swatches: int  # of those, the ones that are legend swatches
    ignored: int = (
        0  # coloured shapes ignored because this guide's key defines symbols, not colours
    )


def _prepare(doc: ParsedDocument) -> list[_PageMarks]:
    """Two passes: find each page's own legend (swatches and text key), then read each page's marks
    with the legend that applies to it. A key on page 1 governs the symbols of pages 2 and 3."""
    first = [(p, *find_marks_and_legend(p)) for p in doc.pages]
    own = {p.number: lg for p, lg, _ in first if lg}
    out = []
    for page, own_legend, rest in first:
        legend = legend_for(own, page.number)
        # a text key's symbols; a bullet key's bullet means its colour, so it is a mark of its own
        symbols = (
            {e.symbol for e in legend.entries if e.symbol and not e.colour} if legend else set()
        )
        skip = own_legend.text_boxes if own_legend else ()
        syms = symbol_marks(page, symbols, skip) if symbols else []
        syms += bullet_marks(page, legend, skip)  # ADR 0065
        swatches = len(group_marks(page)) + len(glyph_marks(page)) - len(rest)
        coloured = [m for m in rest if m.colour]
        # shapes count only beside a swatch legend: a key of symbols or of coloured bullets makes a
        # coloured shape a cell fill, a logo or a swatch's box (ADR 0017, ADR 0065)
        keep_colour = legend is None or any(e.colour and not e.symbol for e in legend.entries)
        kept = (rest if keep_colour else [m for m in rest if not m.colour]) + syms
        out.append(
            _PageMarks(
                page,
                legend,
                kept,
                len(kept) + swatches,
                swatches,
                0 if keep_colour else len(coloured),
            )
        )
    return out


def _is_decoration(m: Matrix) -> bool:
    """No row label, no column header, no key and one colour: nothing could give a mark a meaning.
    Two colours or a symbol stay a matrix (quarantined if unlabelled): they may mean something."""
    return (
        m.legend is None
        and not any(r.label.strip() for r in m.rows)
        and not any(c.strip() for c in m.columns)
        and len({c.mark.colour for c in m.cells}) == 1
        and not any(c.mark.symbol for c in m.cells)
    )


def _build_all(doc: ParsedDocument) -> tuple[list[_Built], list[Finding]]:
    built: list[_Built] = []
    extra: list[Finding] = []
    for pm in _prepare(doc):
        extra += page_findings(pm.page)
        n = pm.page.number
        if pm.ignored:
            extra.append(
                Finding(
                    "info",
                    "ignored_marks",
                    f"{pm.ignored} coloured shapes ignored: the key defines symbols, not colours",
                    n,
                )
            )
        lg = pm.legend
        m = build_matrix(pm.page, pm.marks, lg, lg.page if lg else None)
        if m is None and pm.marks:
            extra.append(
                Finding(
                    "info",
                    "marks_without_table",
                    f"{len(pm.marks)} marks on the page did not form a table",
                    n,
                )
            )
        if m is not None and _is_decoration(m):
            extra.append(Finding("info", "decoration_not_table",
                                 f"{len(m.cells)} same-colour marks with no label, header or key: a motif", n))  # fmt: skip
        elif m is not None:
            built.append(_Built(m, pm.page, pm.total, pm.swatches))
    return built, extra


def _rendered(m: Matrix, images: Mapping[int, PageImage]) -> Matrix:
    """The render check (ADR 0016), then the fills of marks whose colour two swatches share (ADR 0061)."""
    if m.page not in images:
        return m
    m = verify_render(m, images[m.page])
    return read_fills(m, images[m.page], images.get(m.legend_page or 0))


def analyse(doc: ParsedDocument, images: Mapping[int, PageImage] | None = None) -> Analysis:
    """`images` are the rendered pages. Without them the vector data is trusted and the report says so."""
    built, extra = _build_all(doc)
    matrices = carry_segments(carry_headers([b.matrix for b in built]))
    if images is not None:
        matrices = [_rendered(m, images) for m in matrices]
    else:
        extra.append(
            Finding(
                "info",
                "render_unchecked",
                "the rendered page was not compared with the vector data",
                0,
            )
        )
    boiler = boilerplate(doc)
    coverages = [
        check_matrix(m, b.page, b.all_marks, b.swatches, boiler)
        for m, b in zip(matrices, built, strict=True)
    ]
    # ADR 0065: only a table that passed its checks has cells to leave unread; a quarantined one keeps
    # every word where it was
    matrices = [
        m if m.is_quarantined else unread_cells(m, b.page)
        for m, b in zip(matrices, built, strict=True)
    ]
    stmts = tuple((m, tuple(linearise(m))) for m in matrices)
    classes, found = read_class_list(doc)
    extra += found
    count = sum(len(x) for _, x in stmts)
    count += len(classes.items) * len(classes.lob_labels) if classes else 0
    if count == 0 and any(len(p.words) >= 5 for p in doc.pages):
        extra.append(
            Finding(
                "warn",
                "no_statements",
                "this document produced no appetite statements: it may use an encoding this parser does not read",
                0,
            )
        )
    return Analysis(
        tuple(matrices),
        stmts,
        summarise(len(doc.pages), matrices, coverages, count, extra),
        classes,
    )
