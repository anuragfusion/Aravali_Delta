"""CI check: docs/13's never-deleted tests exist (CLAUDE.md §6).

The table under "The suite" lists tests that must be present. The "Planned" table lists promises:
each is due when PLAN.md's "Phases done" line contains its phase (every part of `D/E`). A planned
test that already exists must move up into the table, so the list never lies in either direction.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"`(test_[a-z0-9_]+)`")
_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test_[A-Za-z0-9_]+)\s*\(", re.M)
_DONE = re.compile(r"Phases done[^:\n]*:\**\s*(.+)")


@dataclass(frozen=True)
class Listed:
    required: set[str]
    planned: list[tuple[set[str], str]]  # (phases, test)


def parse(doc: str) -> Listed:
    section = doc.split("## The suite", 1)[1].split("\n## ", 1)[0]
    table, _, planned = section.partition("### Planned")
    rows = [(r.split("|")[1].strip(), r) for r in planned.splitlines() if r.startswith("|")]
    return Listed(
        {n for line in table.splitlines() if line.startswith("|") for n in _NAME.findall(line)},
        [(set(ph.split("/")), n) for ph, line in rows for n in _NAME.findall(line)],
    )


def done_phases(plan: str) -> set[str]:
    m = _DONE.search(plan)
    return {p.strip() for p in m.group(1).split(",") if p.strip()} if m else set()


def existing_tests(root: Path) -> set[str]:
    return {n for f in root.rglob("test_*.py") for n in _DEF.findall(f.read_text())}


def check(doc: str, plan: str, have: set[str]) -> list[str]:
    done = done_phases(plan)
    if not done:
        return ["PLAN.md has no 'Phases done' line: planned tests cannot be dated"]
    listed = parse(doc)
    out = [f"never-deleted test is missing: {n}" for n in sorted(listed.required - have)]
    for phases, name in listed.planned:
        if name in have:
            out.append(f"{name} now exists: move it from 'Planned' into the table")
        elif phases <= done:
            out.append(
                f"{name} is due (phase {'/'.join(sorted(phases))} is done) and does not exist"
            )
    return out


def main(root: str = ".") -> int:
    r = Path(root)
    problems = check(
        (r / "docs/13-isolation.md").read_text(),
        (r / "PLAN.md").read_text(),
        existing_tests(r / "tests"),
    )
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
