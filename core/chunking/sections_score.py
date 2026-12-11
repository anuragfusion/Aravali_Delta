"""What the bake-off counts for one page read with sections-v2 + legend-v1 (owner ruling: counts, never
a score). Pure. "Verified" means found on the page's own text with the same forms the row builder
uses (`text_forms`/`on_text`); it says nothing about what the model left out, and a status is checked
against the page, not against its row.

A half that failed to read has None for its counts: a zero would pretend the page was read and empty.
"""

from dataclasses import dataclass
from typing import Any

from core.chunking.legend_schema import LegendReading
from core.chunking.read_page import PageRead
from core.chunking.sections_schema import SectionsReading
from core.chunking.vision import reading_order_text
from core.config.settings import WrapGeometry
from core.enrichment.label_wrap import wrapped_occurrences
from core.enrichment.legend_candidates import candidates_from_reading
from core.enrichment.sections_rows import on_text, text_forms
from core.models.blocks import Page

_FIELDS = ("classes_named", "classes_verified", "headings_named", "headings_null",
           "headings_verified", "statuses_named", "statuses_verified",
           "row_conditions_named", "row_conditions_verified")  # fmt: skip


@dataclass(frozen=True)
class SectionsScore:
    classes_named: int | None
    classes_verified: int | None
    headings_named: int | None  # not null
    headings_null: int | None
    headings_verified: int | None
    statuses_named: int | None
    statuses_verified: int | None
    row_conditions_named: int | None
    row_conditions_verified: int | None
    legend_entries: int | None
    legend_entries_verified: int | None
    dropped_blank: int
    unread: bool
    failure: str | None  # "sections:off_schema;legend:gateway": which half and why


def _printed(x: str, forms: set[str], page: Page, wrap: WrapGeometry | None) -> bool:
    """On the page's text, or (with `wrap`) a label wrapped over one column: the live rule."""
    return on_text(x, forms) or (wrap is not None and bool(wrapped_occurrences(page, x, wrap)))


def _sections(
    r: SectionsReading, forms: set[str], page: Page, wrap: WrapGeometry | None
) -> dict[str, int | None]:
    secs = r.cleaned().sections
    cls = [c for s in secs for c in s.classes]
    heads = [s.heading for s in secs if s.heading is not None]
    stat = [c.printed_status for c in cls if c.printed_status]
    rc = [x.text for s in secs for x in s.row_conditions]

    def ok(xs: list[str], by_wrap: bool = False) -> int:
        return sum(_printed(x, forms, page, wrap if by_wrap else None) for x in xs)

    return {
        "classes_named": len(cls), "classes_verified": ok([c.label for c in cls], True),
        "headings_named": len(heads), "headings_null": len(secs) - len(heads),
        "headings_verified": ok(heads, True),
        "statuses_named": len(stat), "statuses_verified": ok(stat),
        "row_conditions_named": len(rc), "row_conditions_verified": ok(rc),
    }  # fmt: skip


def score_sections(
    sec: PageRead[SectionsReading],
    leg: PageRead[LegendReading],
    page: Page,
    wrap: WrapGeometry | None = None,
) -> SectionsScore:
    text = reading_order_text(page)
    counts: dict[str, int | None] = dict.fromkeys(_FIELDS)
    legend: dict[str, int | None] = {"legend_entries": None, "legend_entries_verified": None}
    dropped = 0
    if sec.reading is not None:
        counts = _sections(sec.reading, text_forms(text), page, wrap)
        dropped += sec.reading.dropped_blank
    if leg.reading is not None:
        d = candidates_from_reading(leg.reading, text, page.number)
        legend = {"legend_entries": len(d.entries) + len(d.unverified),
                  "legend_entries_verified": len(d.entries)}  # fmt: skip
        dropped += d.dropped_blank
    why = [f"{n}:{p.failure}" for n, p in (("sections", sec), ("legend", leg)) if p.failure]
    return SectionsScore(**counts, **legend, dropped_blank=dropped, unread=bool(why),
                         failure=";".join(why) or None)  # fmt: skip


def reading_names(
    sec: PageRead[SectionsReading], page: Page, wrap: WrapGeometry | None = None
) -> dict[str, list[dict[str, Any]]] | None:
    """The names themselves, each with whether the page prints it: a count cannot tell "right number,
    wrong classes" (owner, 2026-12-12). None for an unread page: never an empty list."""
    if sec.reading is None:
        return None
    forms = text_forms(reading_order_text(page))
    secs = sec.reading.cleaned().sections
    return {
        "classes": [{"label": c.label, "heading": s.heading, "verified": _printed(c.label, forms, page, wrap)}
                    for s in secs for c in s.classes],
        "headings": [{"text": s.heading, "verified": _printed(s.heading, forms, page, wrap)}
                     for s in secs if s.heading is not None],
        "row_conditions": [{"class_label": x.class_label, "text": x.text,
                            "verified": on_text(x.text, forms)}
                           for s in secs for x in s.row_conditions],
    }  # fmt: skip
