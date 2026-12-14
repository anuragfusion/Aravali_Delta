"""NAICS 2022 (Census) and SIC (SEC) code lists for `class_codes`. Both are US government works.

# VERIFY: the SEC list names no edition, so SIC rows load with system_version NULL (docs/verify.md).
"""

import csv
from datetime import date
from pathlib import Path
from typing import Any

DATA = Path(__file__).with_name("data")
FILES = {"NAICS": DATA / "naics_2022.csv", "SIC": DATA / "sic.csv"}


def load_class_codes(path: Path, system: str) -> list[dict[str, Any]]:
    """One dict per CSV row. A blank system_version is NULL, never an empty string."""
    with path.open(newline="") as f:
        return [
            {
                "system": system,
                "code": r["code"],
                "system_version": r["system_version"] or None,
                "description": r["title"],
                "source": r["source"],
                "source_url": r["source_url"],
                "fetched_at": date.fromisoformat(r["fetched_at"]),
            }
            for r in csv.DictReader(f)
        ]


def all_class_codes() -> list[dict[str, Any]]:
    return [r for system, path in FILES.items() for r in load_class_codes(path, system)]
