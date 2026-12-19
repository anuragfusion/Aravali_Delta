"""The answer lab's test set: questions with expected answers, run twice and graded by code.

A = what the live search returns today. B = the same plus the chunks the product hides, labelled
"state not confirmed". `added_by=draft` rows were drafted from the stored guides by the builder and
are not truth until a person has checked them."""

import asyncio
import csv
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from core.llm.errors import GatewayError
from ops.answer_check import NOT_FOUND, grade
from ops.answer_lab import Asked, BudgetError, Lab, Result

CASES = Path("ops/answer_cases.csv")
RUNS = Path(".dev/answer_runs")
MODES = {"A": False, "B": True}


@dataclass(frozen=True)
class Case:
    question: str
    expected: str
    added_by: str


@dataclass(frozen=True)
class Row:
    question: str
    expected: str
    mode: str
    grade: str
    answer: list[str]
    removed: list[str]
    seconds: float
    cost: float


def load_cases(path: Path = CASES) -> list[Case]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [Case(r["question"], r["expected"], r["added_by"]) for r in csv.DictReader(f)]


def save_cases(cases: Sequence[Case], path: Path = CASES) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["question", "expected", "added_by"], lineterminator="\n")
        w.writeheader()
        w.writerows(asdict(c) for c in cases)
    tmp.replace(path)


def add_case(question: str, expected: str, path: Path = CASES) -> None:
    """The same question again replaces its expected answer."""
    q = " ".join(question.split())
    rest = [c for c in load_cases(path) if c.question.lower() != q.lower()]
    save_cases([*rest, Case(q, " ".join(expected.split()) or NOT_FOUND, "you")], path)


def remove_case(question: str, path: Path = CASES) -> None:
    save_cases([c for c in load_cases(path) if c.question != question], path)


def to_row(case: Case, mode: str, r: Result) -> Row:
    said = [c.claim.text for c in r.kept]
    removed = [f"{c.claim.text} ({c.problem})" for c in r.checked if c.problem]
    secs = round(sum(r.ms.values()) / 1000, 1)
    return Row(case.question, case.expected, mode, grade(case.expected, said), said, removed, secs, float(r.cost))  # fmt: skip


async def run_case(lab: Lab, case: Case) -> list[Row]:
    """One reading of the question serves both modes, so only the sources differ between them."""
    rows: list[Row] = []
    asked: Asked | None = None
    for mode, hidden in MODES.items():
        try:
            r = await lab.ask(case.question, hidden, asked)
            asked = r.asked
            rows.append(to_row(case, mode, r))
        except (GatewayError, BudgetError) as e:
            rows.append(Row(case.question, case.expected, mode, "error", [], [str(e)], 0, 0))
    return rows


async def run_all(lab: Lab, cases: Sequence[Case], rows: list[Row]) -> Path:
    """Fills `rows` as cases finish (the page watches it), then writes one JSON file per run."""
    gate = asyncio.Semaphore(3)

    async def one(c: Case) -> None:
        async with gate:
            rows.extend(await run_case(lab, c))

    await asyncio.gather(*(one(c) for c in cases))
    RUNS.mkdir(parents=True, exist_ok=True)
    out = RUNS / f"{datetime.now(UTC):%Y%m%dT%H%M%S}.json"
    out.write_text(json.dumps([asdict(r) for r in rows], indent=1))
    return out


def latest() -> list[Row]:
    files = sorted(RUNS.glob("*.json")) if RUNS.exists() else []
    return [Row(**r) for r in json.loads(files[-1].read_text())] if files else []


def summary(rows: Sequence[Row]) -> dict[str, Counter[str]]:
    return {m: Counter(r.grade for r in rows if r.mode == m) for m in MODES}
