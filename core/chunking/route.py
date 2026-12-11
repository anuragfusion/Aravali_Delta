"""Which readers apply to a page besides the sections reader."""

from dataclasses import dataclass

from core.chunking.legend import find_marks_and_legend
from core.models.blocks import Page


@dataclass(frozen=True)
class Route:
    matrix: bool  # coloured or symbol marks the deterministic matrix reader can use
    legend: bool  # a swatch legend or text key was found on this page


def route_for(page: Page) -> Route:
    """Every page goes to the sections reader; there is no skip route. This only says whether the
    matrix reader and the legend call ALSO apply. An empty result is never "searched and found
    nothing"."""
    legend, marks = find_marks_and_legend(page)
    return Route(matrix=bool(marks), legend=legend is not None)
