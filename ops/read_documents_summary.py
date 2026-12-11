"""What one batch summary line says about a DocumentRead. Pure: no IO, no model."""

from collections import Counter

from core.enrichment.read_document import DocumentRead
from core.enrichment.sections_rows import NO_LINE


def summarise(out: DocumentRead) -> dict[str, object]:
    """rows: distinct (page, class, line). verified_classes: distinct (page, class) the page prints,
    with or without a printed line (a NO_LINE class is on the page). unverified: reason -> distinct
    (page, kind, text) that no chunk of the page verified."""
    rows: set[tuple[int, str, str]] = set()
    classes: set[tuple[int, str]] = set()
    per_page: dict[int, list[dict[tuple[str, str], str]]] = {}
    for chunk, drafts in out.rows:
        page = chunk.page_start or 0
        rows |= {(r.draft.page or 0, r.draft.class_label, r.draft.lob_code) for r in drafts.rows}
        classes |= {(r.draft.page or 0, r.draft.class_label) for r in drafts.rows}
        classes |= {
            (page, u.text) for u in drafts.unverified if u.kind == "class" and u.reason == NO_LINE
        }
        per_page.setdefault(page, []).append(
            {(u.kind, u.text): u.reason for u in drafts.unverified}
        )
    reasons: Counter[str] = Counter()
    for page, chunks in per_page.items():
        for key in set.intersection(*(set(c) for c in chunks)):
            if key[0] == "class" and (page, key[1]) in classes:
                continue
            reasons[chunks[0][key]] += 1
    return {"rows": len(rows), "verified_classes": len(classes), "unverified": dict(reasons)}
