"""Legend candidates: what the legend reader said, kept only if the page proves it (ADR 0038 addendum f).

The model gives a mark, the printed wording and the printed evidence line. Code checks, with the same
normalisation the sections reader uses, that the evidence is on the page and the wording is inside the
evidence. There is NO level here: a candidate is a proposal for a person to confirm, never a level.

`mark_is_hint` is True when the mark is not a raw token of the evidence AND of the page's own text (an
image description such as "green square swatch", or a drawn mark the model read off the image). A hint mark is NEVER used to match cells or anything else: nothing in this
module, or after it, may use it for matching. It is shown to a reviewer only.
"""

from dataclasses import dataclass

from core.chunking.legend_schema import LegendReading
from core.enrichment.row_locality import has_tokens, nfkc
from core.enrichment.sections_rows import SectionDrafts, Unverified, on_text, text_forms

EVIDENCE_NOT_ON_PAGE = "evidence_not_on_page"
WORDING_NOT_IN_EVIDENCE = "wording_not_in_evidence"


@dataclass(frozen=True)
class LegendCandidate:
    page: int
    kind: str  # "legend" | "heading" | "lob"
    mark: str | None
    mark_is_hint: bool
    wording: str
    evidence: str


@dataclass(frozen=True)
class LegendDrafts:
    entries: tuple[LegendCandidate, ...] = ()
    unverified: tuple[Unverified, ...] = ()
    dropped_blank: int = 0

    def counts(self) -> dict[str, int]:
        return {
            "entries": len(self.entries),
            "unverified": len(self.unverified),
            "dropped_blank": self.dropped_blank,
        }


def _is_hint(mark: str | None, evidence: str, page_text: str) -> bool:
    """A mark is a text glyph only if it is a raw token of the evidence AND of the PAGE's own text.
    Evidence is compared without symbols, so a model can read a drawn mark off the image and put it in
    its evidence line; the page text is what proves the glyph is really there."""
    if mark is None:
        return False
    needle = nfkc(mark).split()
    return not (
        has_tokens(nfkc(evidence).split(), needle) and has_tokens(nfkc(page_text).split(), needle)
    )


def candidates_from_reading(reading: LegendReading, page_text: str, page_no: int) -> LegendDrafts:
    """Keep an entry only if its evidence is on the page and its wording is inside its evidence."""
    page = text_forms(page_text)
    kept: list[LegendCandidate] = []
    bad: list[Unverified] = []
    for e in reading.cleaned().legend:
        if not on_text(e.evidence, page):
            bad.append(Unverified("legend", e.wording, EVIDENCE_NOT_ON_PAGE))
        elif not on_text(e.wording, text_forms(e.evidence)):
            bad.append(Unverified("legend", e.wording, WORDING_NOT_IN_EVIDENCE))
        else:
            hint = _is_hint(e.mark, e.evidence, page_text)
            kept.append(LegendCandidate(page_no, "legend", e.mark, hint, e.wording, e.evidence))
    return LegendDrafts(tuple(kept), tuple(bad), reading.dropped_blank)


def heading_candidates(drafts: SectionDrafts, page_no: int) -> tuple[LegendCandidate, ...]:
    """One candidate per verified heading, built in code (no model); the heading is its own evidence."""
    return tuple(LegendCandidate(page_no, "heading", None, False, h, h) for h in drafts.headings)


def lob_candidates(drafts: SectionDrafts, page_no: int) -> tuple[LegendCandidate, ...]:
    """One candidate per verified PRINTED line, built in code; the text is its own evidence. Text, not a code."""
    return tuple(LegendCandidate(page_no, "lob", None, False, t, t) for t in drafts.lobs)
