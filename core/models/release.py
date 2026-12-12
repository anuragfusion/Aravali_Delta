"""Types for releasing a halted run (invariant 3)."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID


class ReleaseError(Exception):
    """A decision refused. `code` picks the HTTP status in api/; the message holds no content."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # not_found | not_decidable | drift | bytes_gone


COUNT_KEYS = ("to_embed", "to_touch", "replaced", "absent", "live")  # what the reviewer saw
# A confirming crawl's halt on unchanged bytes has no delta (check_absence_halt): it records these only.
ABSENCE_KEYS = ("absent", "live")


def seen_keys(proposed: dict[str, Any]) -> tuple[str, ...]:
    """The counts a halt recorded, so the release compares exactly what the reviewer saw."""
    return ABSENCE_KEYS if set(proposed) == set(ABSENCE_KEYS) else COUNT_KEYS


@dataclass(frozen=True)
class HaltedRun:
    run_id: UUID
    tenant_id: str
    queue: str
    source_id: UUID | None
    object_key: str
    is_decidable: bool  # the live halt: undecided, has a diff, source halted, latest such run
    parser_version: str | None
    normaliser_version: str | None
    proposed: dict[str, Any]
    mode: str = "normal"  # the halted run's: a re-enrich halt is released through re-enrich
    enrichment_version: str | None = None
    reader_version: str | None = None  # what the reviewer saw was read under (ADR 0052)
