"""What the resolve stage returns for a request (docs/03 `resolution`). Pure data."""

from collections.abc import Mapping
from dataclasses import dataclass

from core.models.resolution import Gap, MultiState


@dataclass(frozen=True)
class Truncated:
    """Carriers matched by the class and states, against how many were resolved. A carrier cut by the
    cap is a false no made by truncation, so the producer is always told."""

    matched: int
    resolved: int


@dataclass(frozen=True)
class Resolution:
    by_lob: Mapping[str, MultiState]  # one answer per line of business; a line is never merged
    skipped: str | None = (
        None  # no_class_label | no_licensed_jurisdictions | no_carriers (discovery ran) | a reason discovery did not run
    )
    truncated: Truncated | None = None
    gaps: tuple[Gap, ...] = ()  # carrier-level: asked, nothing answered, no line to name
