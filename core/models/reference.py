"""Reference data as plain values (no database here)."""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Jur:
    code: str  # ISO 3166-2, "US-TX"
    country: str
    name: str
    kind: str  # state | district | territory | province


@dataclass(frozen=True)
class Reference:
    jurisdictions: tuple[Jur, ...]
    # (jurisdiction code, lob code) -> private_market. A key that is absent is NULL: nobody has
    # checked, which is never read as False (invariant 17).
    private_market: Mapping[tuple[str, str], bool | None] = field(default_factory=dict)

    def universe(self, country: str) -> list[str]:
        """What "all states" means: states and the district, or provinces. Never a territory."""
        kinds = ("state", "district") if country == "US" else ("province",)
        return sorted(
            j.code for j in self.jurisdictions if j.country == country and j.kind in kinds
        )
