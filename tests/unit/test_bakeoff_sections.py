"""The sections-v2 path of the bake-off: both reads per page, one line, resume, budget, report.
A fake gateway; no network, no model. Fictitious words only."""

import asyncio
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from core.chunking.legend_schema import LegendReading
from core.chunking.sections_schema import PROMPTS, ReadClass, ReadSection, SectionsReading
from core.config.settings import Settings
from core.models.spend import SpendRecord
from ops import bakeoff_run
from ops.bakeoff_pages import PageRef, call_key, load_done
from ops.bakeoff_sections import is_sections, key_slot, loop, parse_inputs, parse_readers, run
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
    texts: list[str] = []
    images: list[tuple[bytes, ...]] = []

    def __init__(self, sink, cost: str = "1") -> None:  # type: ignore[no-untyped-def]
        self.sink, self.cost = sink, Decimal(cost)

    async def llm_extract_page(self, system, text, schema, scope, images=()):  # type: ignore[no-untyped-def]
        Fake.calls.append(schema.__name__)
        Fake.systems.append(system)
        Fake.texts.append(text)
        Fake.images.append(images)
        await self.sink(
            SpendRecord(
                UUID(int=1), "GLOBAL", UUID(scope.trace_id), "extract", "m", 10, 5, self.cost, "USD"
            )
        )
        if schema is LegendReading:
            return LegendReading()
        return SectionsReading(sections=[ReadSection(classes=[ReadClass(label="Class A")])])


def ctx() -> dict:
    Fake.calls, Fake.systems, Fake.texts, Fake.images = [], [], [], []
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
    assert out[:3] == list(NOTES) and len(NOTES) == 3
    assert out[1].startswith("NOTE: labels were written with Claude's help;")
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
    assert out[:3] == list(NOTES)
    heads = [x.strip().split("  ")[:2] for x in out if x.startswith("  alias")]
    assert heads == [
        ["alias-1", "sections-v2"],
        ["alias-1", "sections-v3"],
        ["alias-2", "sections-v2"],
    ]
    assert not any(w in "\n".join(out).lower() for w in ("winner", "rank", "best", "accuracy"))


# --- the image-only input (owner order 2026-12-11) ---------------------------------------------


def test_the_text_image_call_key_is_unchanged_and_the_image_key_is_distinct() -> None:
    ref = REFS[0]
    assert call_key("m", key_slot("sections-v2", "text+image"), ref, 1) == "m|sections-v2|s1|1|1"
    img = call_key("m", key_slot("sections-v2", "image"), ref, 1)
    assert img == "m|sections-v2|image|s1|1|1" and img != call_key("m", "sections-v2", ref, 1)


def test_variants_parse_for_sections_and_an_unknown_one_is_refused() -> None:
    assert parse_inputs(None) == ["text+image"]  # an old command line is unchanged
    assert parse_inputs("image,text+image") == ["image", "text+image"]
    assert parse_inputs("image") == ["image"]
    with pytest.raises(SystemExit, match="unknown"):
        parse_inputs("text")


async def test_the_image_input_sends_no_page_text_and_scoring_still_uses_the_text_layer(
    tmp_path: Path,
) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx() | {"inputs": ["image"]}, out)
    (line,) = lines(out)
    assert all(t == "Read this page.\n<data>\n\n</data>" for t in Fake.texts)
    assert Fake.calls == ["SectionsReading", "LegendReading"]
    assert all(i == (PNG,) for i in Fake.images)
    assert line["input"] == "image" and line["variant"] == "sections-v2|image"
    assert line["score"]["classes_verified"] == 1  # "Class A" is on the page's text layer


async def test_both_inputs_make_their_own_calls_and_resume_pays_nothing_twice(
    tmp_path: Path,
) -> None:
    out = tmp_path / "calls.jsonl"
    both = ctx() | {"inputs": ["text+image", "image"]}
    await loop(REFS[:1], ["alias-1"], both, out)
    got = lines(out)
    assert sorted(x["input"] for x in got) == ["image", "text+image"]
    assert len(Fake.calls) == 4  # (sections + legend) per input
    assert [x["variant"] for x in got if x["input"] == "text+image"] == ["sections-v2"]
    n = len(Fake.calls)
    done, _ = load_done(out)
    assert call_key("alias-1", "sections-v2|image", REFS[0], 1) in done
    await loop(REFS[:1], ["alias-1"], both, out)
    assert len(Fake.calls) == n and len(lines(out)) == 2


async def test_an_old_file_without_the_input_field_resumes_as_text_image(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx(), out)
    old = [{k: v for k, v in x.items() if k != "input"} for x in lines(out)]
    out.write_text("".join(json.dumps(x) + "\n" for x in old))
    await loop(REFS[:1], ["alias-1"], ctx() | {"inputs": ["text+image", "image"]}, out)
    assert Fake.calls == ["SectionsReading", "LegendReading"]  # only the image input is new


def test_the_dry_run_counts_both_inputs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import argparse

    docs = [{"carrier": "carrier-A", "file": "a.pdf", "sha": "s1",
             "pages": [{"n": 1, "chars": 100, "w": 612.0, "h": 792.0}]}]  # fmt: skip
    (tmp_path / "manifest.json").write_text(json.dumps(docs))

    def go(variants: str | None) -> str:
        a = argparse.Namespace(corpus=tmp_path, pages=1, must=[], models="m1,m2",
                               reader="sections-v2,sections-v3", repeats=2, variants=variants,
                               budget=Decimal(5), dry_run=True)  # fmt: skip
        asyncio.run(run(a))
        return capsys.readouterr().out

    one_in, two_in = go(None), go("text+image,image")
    assert one_in.startswith("1 pages, 12 calls")  # 1 page x 2 models x (2+1) x 1 x 2 repeats
    assert two_in.startswith("1 pages, 24 calls")
    cost = lambda t: Decimal(t.split("estimated $")[1].split(" to ")[0])  # noqa: E731
    assert cost(two_in) > cost(one_in)


def _row(**kw: Any) -> dict:
    sc = {"classes_named": 2, "classes_verified": 1, "headings_named": 1, "headings_null": 0,
          "headings_verified": 1, "statuses_named": 0, "statuses_verified": 0,
          "row_conditions_named": 0, "row_conditions_verified": 0, "legend_entries": 0,
          "legend_entries_verified": 0, "dropped_blank": 0, "unread": False, "failure": None}  # fmt: skip
    base = {"reader": "sections-v2", "model": "alias-1", "file": "a.pdf", "sha": "s1", "page": 1,
            "repeat": 1, "ok": True, "error": None, "cost_usd": 1.0, "input": "text+image"}  # fmt: skip
    score = sc | kw.pop("score", {})
    return base | kw | {"score": score}


def test_the_report_groups_by_input_and_never_merges_text_image_with_image() -> None:
    out = format_sections_report([_row(), _row(input="image")])
    heads = [x.strip().split("  ")[:3] for x in out if x.startswith("  alias")]
    assert heads == [
        ["alias-1", "sections-v2", "image"],
        ["alias-1", "sections-v2", "text+image"],
    ]


def test_the_report_shows_every_count_per_repeat_with_its_range() -> None:
    rows = [
        _row(repeat=1, score={"classes_verified": 41, "classes_named": 44}),
        _row(repeat=2, score={"classes_verified": 40, "classes_named": 44}),
        _row(repeat=3, score={"classes_verified": 42, "classes_named": 45, "headings_null": 2}),
    ]
    text = "\n".join(format_sections_report(rows))
    assert "per repeat  41/44 40/44 42/45  (range 40-42)" in text
    assert "null headings" in text and "0 0 2  (range 0-2)" in text
    assert "unread pages" in text and "repeats complete: 3 of 3" in text


def test_an_incomplete_repeat_is_not_shown_and_is_said() -> None:
    p2 = {"sha": "s2"}
    rows = [_row(), _row(**p2), _row(repeat=2, score={"classes_verified": 9})]  # r2 lacks page s2
    text = "\n".join(format_sections_report(rows))
    assert "repeats complete: 1 of 2" in text and "the other 1 lack a page" in text
    assert "per repeat  2/4" in text and "9/" not in text.split("per repeat")[1].split("\n")[0]


async def test_each_line_keeps_the_class_names_with_whether_the_page_prints_them(
    tmp_path: Path,
) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx(), out)
    (line,) = lines(out)
    names = line["names"]
    assert sum(c["verified"] for c in names["classes"]) == line["score"]["classes_verified"]
    assert len(names["classes"]) == line["score"]["classes_named"]


async def test_each_line_scores_the_same_read_with_wrap_off_and_on(tmp_path: Path) -> None:
    out = tmp_path / "calls.jsonl"
    await loop(REFS[:1], ["alias-1"], ctx(), out)
    (line,) = lines(out)
    assert line["score"]["classes_verified"] == 1  # today's rule, unchanged
    assert line["score_wrap"]["classes_verified"] == 1  # B5 adds only: never fewer


def test_the_wrap_report_reads_score_wrap_and_drops_lines_without_it() -> None:
    from ops.bakeoff_sections_report import with_wrap_scores

    old = {"file": "f", "page": 1, "score": {"classes_verified": 1}}
    new = old | {"score_wrap": {"classes_verified": 3}}
    assert with_wrap_scores([old, new]) == [new | {"score": {"classes_verified": 3}}]
