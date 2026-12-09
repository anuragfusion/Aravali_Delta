"""No reader of `appetite_rows` answers from a row whose chunk is not live (ADR 0029, owner
2026-12-09). The rule lives in a convention: `appetite_rows.state` has no retired value, so a row
stays `live` after its chunk retires (20,958 of them on dev after the e3 re-enrich), and the answer is
right only because each query joins `chunk_ledger` and asks for `state = 'live'`. A reader that forgets
the join shows retired terms as current with no error and no halt. This test makes the convention
fail loudly: every SQL statement in core/ that reads `appetite_rows` must join the live chunk, or be
named here with its reason. Pure: it reads the source, no database."""

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
READS = re.compile(r"\b(?:FROM|JOIN)\s+appetite_rows\b", re.I)
JOINED = re.compile(r"JOIN\s+chunk_ledger\s+(\w+)", re.I)
# Reads that are meant to see a chunk that is not live, each with its reason.
ALLOWED = {
    "core/db/repositories/re_enrich.py": "reads the rows of ONE named chunk (`source_chunk_id = c.chunk_id`) to compare a re-enrichment with them",
    "core/db/repositories/changes.py": "the change feed: it joins chunk_ledger on purpose to read a RETIRED chunk's rows as 'before' and 'gone'",
}


def _sql_strings(path: Path) -> list[str]:
    """Every string constant of a module, and each adjacent-literal/concatenated statement as one."""
    tree = ast.parse(path.read_text())
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = [
                n.value
                for n in ast.walk(node)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            ]
            found.append(" ".join(parts))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
    return found


def unjoined(sql: str) -> bool:
    """True if this statement reads appetite_rows without joining the chunk and asking it to be live."""
    if not READS.search(sql):
        return False
    # the alias of the JOINED chunk must be asked for live: `a.state = 'live'` is the row, not the chunk
    return not any(
        re.search(rf"\b{m.group(1)}\.state\s*=\s*'live'", sql, re.I) for m in JOINED.finditer(sql)
    )


def test_a_reader_that_forgets_the_live_chunk_is_found() -> None:
    assert unjoined("SELECT a.appetite FROM appetite_rows a WHERE a.state = 'live'")
    assert unjoined(
        "SELECT 1 FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
    )
    assert not unjoined(
        "SELECT 1 FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
        "WHERE a.state = 'live' AND c.state = 'live'"
    )


def test_no_reader_of_appetite_rows_skips_the_live_chunk_join() -> None:
    bad: dict[str, int] = {}
    for path in sorted(Path("core").rglob("*.py")):
        rel = path.as_posix()
        if rel in ALLOWED:
            continue
        n = sum(1 for sql in _sql_strings(path) if unjoined(sql))
        if n:
            bad[rel] = n
    assert not bad, f"reads appetite_rows without joining the live chunk: {bad}"


def test_every_allowed_exception_still_reads_appetite_rows() -> None:
    """An allowance for code that no longer reads the table is a hole left open."""
    for rel in ALLOWED:
        assert any(READS.search(s) for s in _sql_strings(Path(rel))), rel
