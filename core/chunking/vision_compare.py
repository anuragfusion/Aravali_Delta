"""PROTOTYPE: read a page twice and keep only what both reads agree on (ADR 0018).

The code checks in `vision.py` prove a label is on the page, not that a symbol was read right. Two
independent reads (different resolution) catch a one-off misreading: a statement both reads give
with the same value is `agreed`; one whose value differs is `disputed` and goes to a person with
both values; one only a single read gave is `single`. Nothing here makes a statement live.
"""

import asyncio
from collections import Counter
from dataclasses import dataclass
from typing import Any

from core.chunking.vision import ReadStatement, VisionResult, check_reading, norm, read_page
from core.models.blocks import Page
from core.models.tables import Finding


def _keyed(statements: tuple[ReadStatement, ...]) -> dict[tuple[str, str, int], ReadStatement]:
    """Row and column, plus which time that pair has appeared: a label that repeats (in another
    group or table) is matched in page order, never merged. The title is left out: two reads word
    it differently."""
    seen: Counter[tuple[str, str]] = Counter()
    out = {}
    for s in statements:
        pair = (norm(s.row), norm(s.column))
        out[(*pair, seen[pair])] = s
        seen[pair] += 1
    return out


@dataclass(frozen=True)
class Comparison:
    agreed: tuple[ReadStatement, ...]
    disputed: tuple[tuple[ReadStatement, ReadStatement], ...]
    single: tuple[ReadStatement, ...]
    findings: tuple[Finding, ...]
    needs_review: bool = True  # two agreeing reads are better evidence, still not proof


def compare(first: VisionResult, second: VisionResult, page_no: int) -> Comparison:
    a = _keyed(first.statements)
    b = _keyed(second.statements)
    agreed = tuple(s for k, s in a.items() if k in b and b[k].value == s.value)
    disputed = tuple((s, b[k]) for k, s in a.items() if k in b and b[k].value != s.value)
    single = tuple(s for k, s in a.items() if k not in b) + tuple(
        s for k, s in b.items() if k not in a
    )
    notes = []
    if disputed or single:
        notes.append(
            Finding(
                "warn",
                "vision_reads_differ",
                f"{len(disputed)} values differ and {len(single)} statements appear in one read only",
                page_no,
            )
        )
    return Comparison(agreed, disputed, single, tuple(notes))


async def read_twice(gateway: Any, pngs: tuple[bytes, bytes], page: Page, scope: Any) -> Comparison:
    """`pngs` are the same page rendered at two different resolutions."""
    one, two = await asyncio.gather(*(read_page(gateway, png, scope) for png in pngs))
    return compare(check_reading(one, page), check_reading(two, page), page.number)
