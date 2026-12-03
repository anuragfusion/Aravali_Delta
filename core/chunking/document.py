"""A whole parsed document -> matrices, statements and a report. Pure: no IO, no model."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace

from core.chunking.checks import check_matrix, page_findings, summarise
from core.chunking.legend import discover_legend, legend_for
from core.chunking.marks import group_marks
from core.chunking.matrix import build_matrix
from core.chunking.render import PageImage, verify_render
from core.chunking.statements import linearise
from core.models.blocks import Page, ParsedDocument
from core.models.tables import Finding, Legend, Matrix, ParseReport, Statement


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


BOILERPLATE_SHARE = 0.4  # text on at least this share of pages (and 3+) is page furniture


def _boilerplate(doc: ParsedDocument) -> frozenset[str]:
    seen: Counter[str] = Counter()
    for page in doc.pages:
        seen.update({w.text.strip() for w in page.words})
    floor = max(3, int(BOILERPLATE_SHARE * len(doc.pages)))
    return frozenset(t for t, n in seen.items() if n >= floor)


CARRY_TOL = 3.0  # points: a continuation page's columns sit where the previous page's did


def carry_headers(matrices: list[Matrix]) -> list[Matrix]:
    """A table that runs over several pages repeats its header on none, some or all of them. A page
    with no header at all, whose columns line up with the previous page's, inherits it."""
    out: list[Matrix] = []
    for m in matrices:
        prev = out[-1] if out else None
        blank = not any(m.columns)
        aligned = (
            prev is not None
            and prev.page == m.page - 1
            and len(prev.col_x) == len(m.col_x)
            and all(abs(a - b) <= CARRY_TOL for a, b in zip(prev.col_x, m.col_x, strict=True))
        )
        if prev is not None and blank and aligned:
            m = replace(m, columns=prev.columns, caption=m.caption or prev.caption)
            m.findings.append(
                Finding("info", "header_carried", f"header carried from page {prev.page}", m.page)
            )
        out.append(m)
    return out


def analyse(doc: ParsedDocument, images: Mapping[int, PageImage] | None = None) -> Analysis:
    """`images` are the rendered pages. Without them the vector data is trusted and the report says so."""
    found = [(p, group_marks(p)) for p in doc.pages]
    own: dict[int, Legend] = {}
    prepared = []
    for page, marks in found:
        legend, rest = discover_legend(page, marks)
        if legend:
            own[page.number] = legend
        prepared.append((page, marks, rest))
    boiler = _boilerplate(doc)
    built: list[_Built] = []
    extra: list[Finding] = []
    for page, marks, rest in prepared:
        extra += page_findings(page)
        legend = legend_for(own, page.number)
        m = build_matrix(page, rest, legend, legend.page if legend else None)
        if m is None and rest:
            extra.append(
                Finding(
                    "info",
                    "marks_without_table",
                    f"{len(rest)} coloured marks on the page did not form a table",
                    page.number,
                )
            )
        if m is not None:
            built.append(_Built(m, page, len(marks), len(marks) - len(rest)))
    matrices = carry_headers([b.matrix for b in built])
    if images is not None:
        matrices = [verify_render(m, images[m.page]) if m.page in images else m for m in matrices]
    else:
        extra.append(
            Finding(
                "info",
                "render_unchecked",
                "the rendered page was not compared with the vector data",
                0,
            )
        )
    coverages = [
        check_matrix(m, b.page, b.all_marks, b.swatches, boiler)
        for m, b in zip(matrices, built, strict=True)
    ]
    stmts = tuple((m, tuple(linearise(m))) for m in matrices)
    report = summarise(len(doc.pages), matrices, coverages, sum(len(s) for _, s in stmts), extra)
    return Analysis(tuple(matrices), stmts, report)
