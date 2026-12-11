"""The sections-v2 path of the bake-off: both reads per page, one line, resume, budget, report.
A fake gateway; no network, no model. Fictitious words only."""

import asyncio
import json
import re
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest

from core.chunking.legend_schema import LegendReading
from core.chunking.sections_schema import PROMPTS, ReadClass, ReadSection, SectionsReading
from core.config.settings import Settings
from core.models.spend import SpendRecord
from ops import bakeoff_run
from ops.bakeoff_pages import PageRef
from ops.bakeoff_sections import is_sections, loop, parse_readers
from ops.bakeoff_sections_report import NOTES, format_sections_report
from tests.unit.pdf_builders import text_page

pytestmark = pytest.mark.unit
PAGE = text_page(1, ["Class A"], ["Column A"], {})
REFS = [PageRef("carrier-A", "a.pdf", "s1", 1, 100, 612.0, 792.0),
        PageRef("carrier-A", "a.pdf", "s2", 1, 100, 612.0, 792.0)]  # fmt: skip
PNG = b"\x89PNG-fake"


class Fake:
    calls: list[str] = []
    systems: list[str] = []

    def __init__(self, sink, cost: str = "1") -> None:  # type: ignore[no-untyped-def]
        self.sink, self.cost = sink, Decimal(cost)

    async def llm_extract_page(self, system, text, schema, scope, images=()):  # type: ignore[no-untyped-def]
        Fake.calls.append(schema.__name__)
        Fake.systems.append(system)
        await self.sink(
            SpendRecord(
                UUID(int=1), "GLOBAL", UUID(scope.trace_id), "extract", "m", 10, 5, self.cost, "USD"
            )
        )
        if schema is LegendReading:
            return LegendReading()
        return SectionsReading(sections=[ReadSection(classes=[ReadClass(label="Class A")])])


def ctx() -> dict:
    Fake.calls, Fake.systems = [], []
    return {"png": {(r.sha, 1): PNG for r in REFS}, "page": {(r.sha, 1): PAGE for r in REFS},
            "settings": Settings(), "caps": {}, "sem": asyncio.Semaphore(2),
            "repeats": 1, "budget": Decimal(100), "gateway": lambda s, sink: Fake(sink)}  # fmt: skip


def lines(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines()]


def test_default_reader_is_vision_v1_and_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    got = {}
    monkeypatch.setattr("sys.argv", ["x", "c", "o", "--budget", "1"])
    monkeypatch.setattr(
        bakeoff_run.asyncio,
        "run",
        lambda coro: (got.update(a=coro.cr_frame.f_locals["a"]), coro.close()),
    )
    bakeoff_run.main()
    assert got["a"].reader == "vision-v1"


async def test_sections_v2_makes_both_calls_per_page_and_writes_one_line(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx(), out)
    (line,) = lines(out)
    assert Fake.calls == ["SectionsReading", "LegendReading"]
    assert line["reader"] == "sections-v2" and line["model"] == "alias-1"
    assert line["prompt_version"] == "sections-v2" and line["legend_prompt_version"] == "legend-v1"
    assert line["score"]["classes_verified"] == 1 and line["cost_usd"] == 2.0
    assert line["prompt_tokens"] == 20 and line["failures"] == {"sections": None, "legend": None}


async def test_resume_pays_for_no_call_twice_for_sections_v2(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx(), out)
    c = ctx()
    await loop(REFS, ["alias-1"], c, out)
    assert len(lines(out)) == 2 and Fake.calls == ["SectionsReading", "LegendReading"]
    assert c["spent"] == 4  # the whole file, the first run included


async def test_budget_stops_a_sections_v2_run(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS, ["alias-1"], ctx() | {"budget": Decimal(2)}, out)
    assert len(lines(out)) == 1


def test_the_report_prints_both_notes_and_ranks_nothing() -> None:
    row = {"reader": "sections-v2", "model": "alias-1", "file": "a.pdf", "sha": "s1", "page": 1,
           "repeat": 1, "ok": True, "error": None, "cost_usd": 1.0,
           "score": {"classes_named": 2, "classes_verified": 1, "headings_named": 1, "headings_null": 0,
                     "headings_verified": 1, "statuses_named": 0, "statuses_verified": 0,
                     "row_conditions_named": 0, "row_conditions_verified": 0, "legend_entries": 0,
                     "legend_entries_verified": 0, "dropped_blank": 0, "unread": False, "failure": None}}  # fmt: skip
    bad = row | {
        "repeat": 2,
        "score": row["score"] | {"unread": True, "failure": "sections:truncated"},
    }
    out = format_sections_report([row, bad, row | {"model": "alias-2"}])
    assert out[0] == NOTES[0] and out[1] == NOTES[1]
    assert out[0].startswith("NOTE: labels were written with Claude's help;")
    text = "\n".join(out).lower()
    assert "unread: a.pdf p1 r2: sections:truncated" in text
    assert not any(w in text for w in ("winner", "rank", "best", "accuracy"))


def test_bakeoff_code_names_no_model() -> None:
    names = re.compile(
        r"claude|haiku|sonnet|opus|gpt|gemini|pixtral|llama|mistral|nova|bedrock", re.I
    )
    for f in ("ops/bakeoff_sections.py", "ops/bakeoff_sections_report.py", "ops/bakeoff_run.py",
              "core/chunking/sections_score.py"):  # fmt: skip
        src = Path(f).read_text()
        src = "\n".join(x for x in src.splitlines() if "NOTE:" not in x)
        assert not names.search(src), f


def argv_reader(monkeypatch: pytest.MonkeyPatch, *reader: str) -> str:
    got: dict = {}
    monkeypatch.setattr("sys.argv", ["x", "c", "o", "--budget", "1", *reader])
    monkeypatch.setattr(
        bakeoff_run.asyncio,
        "run",
        lambda coro: (got.update(a=coro.cr_frame.f_locals["a"]), coro.close()),
    )
    bakeoff_run.main()
    return got["a"].reader


def test_reader_accepts_both_sections_versions_in_one_run(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (
        argv_reader(monkeypatch, "--reader", "sections-v2,sections-v3") == "sections-v2,sections-v3"
    )
    assert parse_readers("sections-v2,sections-v3") == ["sections-v2", "sections-v3"]
    assert parse_readers("sections-v3") == ["sections-v3"]


def test_vision_v1_cannot_be_mixed_with_a_sections_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match="cannot be mixed"):
        argv_reader(monkeypatch, "--reader", "vision-v1,sections-v3")
    with pytest.raises(SystemExit, match="unknown"):
        parse_readers("sections-v9")


def test_the_default_reader_is_still_vision_v1(monkeypatch: pytest.MonkeyPatch) -> None:
    assert argv_reader(monkeypatch) == "vision-v1"
    assert not is_sections("vision-v1") and is_sections("sections-v3")


BOTH = ["sections-v2", "sections-v3"]


async def test_each_sections_version_is_its_own_call_key_and_resume_pays_nothing_twice(
    tmp_path: Path,
) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx() | {"versions": ["sections-v2"]}, out)
    c = ctx() | {"versions": BOTH}
    await loop(REFS[:1], ["alias-1"], c, out)  # only v3 is new
    got = lines(out)
    assert [(x["reader"], x["variant"]) for x in got] == [
        ("sections-v2",) * 2,
        ("sections-v3",) * 2,
    ]
    assert Fake.calls.count("SectionsReading") == 1
    n = len(Fake.calls)
    await loop(REFS[:1], ["alias-1"], c, out)  # nothing left: nothing paid
    assert len(Fake.calls) == n and len(lines(out)) == 2


async def test_the_legend_call_is_made_once_for_both_versions(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    c = ctx() | {"versions": BOTH}
    await loop(REFS[:1], ["alias-1"], c, out)
    assert Fake.calls == ["SectionsReading", "SectionsReading", "LegendReading"]
    assert [x["cost_usd"] for x in lines(out)] == [2.0, 1.0]  # the legend's cost counted once
    assert c["spent"] == 3


async def test_each_line_records_its_own_prompt_version(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx() | {"versions": BOTH}, out)
    v2, v3 = lines(out)
    assert v2["prompt_version"] == "sections-v2" and v3["prompt_version"] == "sections-v3"
    assert Fake.systems[0] == PROMPTS["sections-v2"] and Fake.systems[1] == PROMPTS["sections-v3"]


def test_the_report_groups_by_model_and_version_and_ranks_nothing() -> None:
    sc = {"classes_named": 2, "classes_verified": 1, "headings_named": 1, "headings_null": 0,
          "headings_verified": 1, "statuses_named": 0, "statuses_verified": 0,
          "row_conditions_named": 0, "row_conditions_verified": 0, "legend_entries": 0,
          "legend_entries_verified": 0, "dropped_blank": 0, "unread": False, "failure": None}  # fmt: skip
    row = {"reader": "sections-v2", "model": "alias-1", "file": "a.pdf", "sha": "s1", "page": 1,
           "repeat": 1, "ok": True, "error": None, "cost_usd": 1.0, "score": sc}  # fmt: skip
    out = format_sections_report([row, row | {"reader": "sections-v3"}, row | {"model": "alias-2"}])
    assert out[0] == NOTES[0] and out[1] == NOTES[1]
    heads = [x.strip().split("  ")[:2] for x in out if x.startswith("  alias")]
    assert heads == [
        ["alias-1", "sections-v2"],
        ["alias-1", "sections-v3"],
        ["alias-2", "sections-v2"],
    ]
    assert not any(w in "\n".join(out).lower() for w in ("winner", "rank", "best", "accuracy"))
