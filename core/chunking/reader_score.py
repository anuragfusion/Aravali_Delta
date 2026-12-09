"""What the reader bake-off counts, pure (owner ruling 2026-12-09).

Every count is a different claim and none is called "accuracy":
  verified / named   the share of what a model NAMED that the page's own text backs up: fabrication,
                     free of any key and any person. It says nothing about what the model left out.
  spacing_only       named labels that fail to verify only because of spacing or a hyphen join: kept
                     apart so a join does not hide inside the fabrication rate.
  uncertain          what the model said it could not place. A model that never uses it cannot doubt.
  agreement          with the CURRENT reader's list, which is its own output and not the truth.
A rate with nothing under it is None, never 0.0.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from core.chunking.vision import PageText, norm
from core.chunking.vision_schema import PageReading
from core.models.blocks import Page


@dataclass(frozen=True)
class PageScore:
    named: int
    verified: int
    spacing_only: int
    uncertain: int
    verified_labels: tuple[str, ...]


def named_labels(reading: PageReading) -> list[str]:
    """What the model says the page names: list items, then the innermost label of each table row."""
    items = [i for lst in reading.lists for i in lst.items]
    return items + [r.label for t in reading.tables for r in t.rows]


def _squash(text: str) -> str:
    return norm(text).replace(" ", "")


def score_page(reading: PageReading, page: Page) -> PageScore:
    pt = PageText.of(page)
    flat = pt.text.replace(" ", "")
    labels = named_labels(reading)
    ok = [x for x in labels if pt.support(x)]
    spacing = [x for x in labels if not pt.support(x) and _squash(x) and _squash(x) in flat]
    return PageScore(len(labels), len(ok), len(spacing), len(reading.uncertain), tuple(ok))


def rate(num: int, den: int) -> float | None:
    return None if den == 0 else num / den


def spread(values: Sequence[float | None]) -> float | None:
    """Half the range over repeated runs; None with fewer than two runs that had data."""
    got = [v for v in values if v is not None]
    return None if len(got) < 2 else (max(got) - min(got)) / 2


def agreement(expected: Sequence[str], got: Sequence[str]) -> tuple[float | None, float | None]:
    """(recall, precision) of `got` against `expected`, as multisets of normalised labels."""
    want, have = Counter(map(norm, expected)), Counter(map(norm, got))
    hit = sum((want & have).values())
    return rate(hit, sum(want.values())), (rate(hit, sum(have.values())) or 0.0)
