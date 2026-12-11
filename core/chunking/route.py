"""Which readers apply to a page besides the sections reader."""

from dataclasses import dataclass

from core.chunking.legend import find_marks_and_legend
from core.models.blocks import Page


@dataclass(frozen=True)
class Route:
    matrix: bool  # coloured or symbol marks the deterministic matrix reader can use


def route_for(page: Page) -> Route:
    """Every page goes to the sections reader AND to the legend call (legend-v1 runs on every page,
    so the route does not decide it). This only says whether the deterministic matrix reader ALSO
    applies. There is no skip route: an empty result is never "searched and found nothing"."""
    _, marks = find_marks_and_legend(page)
    return Route(matrix=bool(marks))
