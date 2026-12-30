"""CI check: 400 lines max per .py file, 50 lines max per function (CLAUDE.md §4).

Complexity (<=10) and argument count (<=5) are enforced by ruff (C901, PLR0913).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

MAX_FILE_LINES = 400
MAX_FUNC_LINES = 50
# TRIAL: insights-pilot/ (track B record, reference only) skipped; owner ruling pending
SKIP_DIRS = {
    ".venv",
    ".git",
    "__pycache__",
    "node_modules",
    ".mypy_cache",
    ".ruff_cache",
    "insights-pilot",
}


def iter_py_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if not SKIP_DIRS & set(p.parts))


def check_file(path: Path) -> list[str]:
    source = path.read_text()
    problems: list[str] = []
    n_lines = len(source.splitlines())
    if n_lines > MAX_FILE_LINES:
        problems.append(f"{path}: {n_lines} lines (max {MAX_FILE_LINES})")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > MAX_FUNC_LINES:
                problems.append(
                    f"{path}:{node.lineno} {node.name}() is {length} lines (max {MAX_FUNC_LINES})"
                )
    return problems


def main(root: str = ".") -> int:
    problems = [p for f in iter_py_files(Path(root)) for p in check_file(f)]
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
