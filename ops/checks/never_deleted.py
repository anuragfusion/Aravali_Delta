"""CI check: docs/13's never-deleted tests exist (CLAUDE.md §6).

The table under "The suite" lists tests that must be present. The "Planned" table lists promises, and
each names the CODE whose arrival makes it due: ``glob :: regex``, searched in the repo. The date of a
phase is not read from PLAN.md, a hand-written line that decides whether a guard is needed; the
existence of the code that needs the guard decides. A planned test that already exists must move up
into the table, so the list never lies in either direction.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"`(test_[a-z0-9_]+)`")
_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test_[A-Za-z0-9_]+)\s*\(", re.M)
_DUE = re.compile(r"`([^`]+)`\s*::\s*`([^`]+)`")


@dataclass(frozen=True)
class Listed:
    required: set[str]
    planned: list[tuple[tuple[str, str] | None, str]]  # ((glob, regex) or None, test)


def parse(doc: str) -> Listed:
    section = doc.split("## The suite", 1)[1].split("\n## ", 1)[0]
    table, _, planned = section.partition("### Planned")
    rows = [r.split("|")[1:-1] for r in planned.splitlines() if r.startswith("|")]
    out: list[tuple[tuple[str, str] | None, str]] = []
    for cells in rows:
        due = _DUE.search(cells[2]) if len(cells) > 2 else None
        out += [(due.groups() if due else None, n) for n in _NAME.findall(cells[1])]  # type: ignore[misc]
    return Listed(
        {n for line in table.splitlines() if line.startswith("|") for n in _NAME.findall(line)}, out
    )


def code_present(root: Path) -> Callable[[str, str], bool]:
    def present(glob: str, pattern: str) -> bool:
        rx = re.compile(pattern, re.M)
        return any(rx.search(f.read_text()) for f in root.glob(glob) if f.is_file())

    return present


def existing_tests(root: Path) -> set[str]:
    return {n for f in root.rglob("test_*.py") for n in _DEF.findall(f.read_text())}


def check(doc: str, have: set[str], present: Callable[[str, str], bool]) -> list[str]:
    listed = parse(doc)
    out = [f"never-deleted test is missing: {n}" for n in sorted(listed.required - have)]
    for due, name in listed.planned:
        if name in have:
            out.append(f"{name} now exists: move it from 'Planned' into the table")
        elif due is None:
            out.append(f"{name} names no code that makes it due: add a `glob` :: `regex` cell")
        elif present(*due):
            out.append(f"{name} is due (code matching {due[1]!r} in {due[0]} exists): write it")
    return out


def main(root: str = ".") -> int:
    r = Path(root)
    problems = check(
        (r / "docs/13-isolation.md").read_text(), existing_tests(r / "tests"), code_present(r)
    )
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
