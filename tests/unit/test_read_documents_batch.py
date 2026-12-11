"""ops.read_documents_batch and its report: fakes only, no database, no model, no network."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

import ops.read_documents_batch as batch
import ops.read_documents_batch_report as report
from core.chunking import legend_schema, sections_schema
from core.config.settings import Settings
from core.models.spend import SpendRecord
from ops.read_document import Loaded
from tests.unit.test_read_document import Fake, chunk, doc

PRICE = Decimal("0.5")


class Paying(Fake):
    """A Fake that records one spend record per call, as the real sink would."""

    def __init__(self, seen: list[SpendRecord], **kw: Any) -> None:
        super().__init__(**kw)
        self.seen = seen

    async def llm_extract_page(self, system: str, *a: Any, **k: Any) -> Any:
        rec = SpendRecord(uuid4(), "GLOBAL", uuid4(), "extract", "m", 1, 1, PRICE, "USD")
        self.seen.append(rec)
        if system != legend_schema.SYSTEM:  # the Fake knows only the v2 sections prompt
            system = sections_schema.SYSTEM
        return await super().llm_extract_page(system, *a, **k)


def loaded(pages: int = 2, text: str = "Class A\nPAGE") -> Loaded:
    cs = [chunk(i, text) for i in range(1, pages + 1)]
    return Loaded(doc(pages), cs, {}, "carrier-A", "p/1", "p/1")


def env(tmp: Path, ids: list[UUID], refused: set[UUID] | None = None, text: str = "Class A\nPAGE"):  # type: ignore[no-untyped-def]
    seen: list[SpendRecord] = []

    async def load(i: UUID) -> Loaded | str:
        return "refused: test" if i in (refused or set()) else loaded(2, text)

    return batch.Env(Paying(seen), load, seen, Settings()), seen


def args(tmp: Path, *flags: str) -> Any:
    return batch.parse([str(tmp), "--ids", str(tmp / "ids"), "--prompt", "sections-v3", *flags])


async def test_a_run_writes_one_doc_file_and_one_summary_line_each(tmp_path: Path) -> None:
    ids = [uuid4(), uuid4()]
    e, _ = env(tmp_path, ids)
    assert await batch.run(args(tmp_path, "--budget", "100"), ids, e) == 0
    for i in ids:
        d = json.loads((tmp_path / "docs" / f"{i}.json").read_text())
        assert d["document_id"] == str(i) and d["carrier"] == "carrier-A"
        assert set(d["pages"]) == {"1", "2"} and d["prompt"] == "sections-v3"
        assert d["reader_version"] and d["unread_pages"] == [] and "counts" in d
        assert d["parser_version"] == "p/1" and d["stored_parser_version"] == "p/1"
    lines = [json.loads(x) for x in (tmp_path / "summary.jsonl").read_text().splitlines()]
    assert [x["document_id"] for x in lines] == [str(i) for i in ids]
    assert lines[0]["pages"] == 2 and lines[0]["cost_usd"] == str(PRICE * 4)
    assert lines[0]["verified_classes"] == 2 and lines[0]["rows"] == 0  # no line: no row
    assert (
        "no_line_of_business" not in lines[0]["unverified"]
    )  # printed on the page: not unverified


async def test_a_refused_document_is_a_summary_line_and_the_run_goes_on(tmp_path: Path) -> None:
    ids = [uuid4(), uuid4()]
    e, _ = env(tmp_path, ids, refused={ids[0]})
    await batch.run(args(tmp_path, "--budget", "100"), ids, e)
    first, second = [json.loads(x) for x in (tmp_path / "summary.jsonl").read_text().splitlines()]
    assert first["refused"] == "refused: test" and second["pages"] == 2
    assert not (tmp_path / "docs" / f"{ids[0]}.json").exists()


async def test_the_budget_stops_the_run_after_the_document_that_reached_it(
    tmp_path: Path, capsys: Any
) -> None:
    ids = [uuid4(), uuid4(), uuid4()]
    e, _ = env(tmp_path, ids)
    await batch.run(args(tmp_path, "--budget", "2"), ids, e)  # one document costs 2.0
    assert len((tmp_path / "summary.jsonl").read_text().splitlines()) == 1
    assert "budget" in capsys.readouterr().out


async def test_resume_skips_a_done_document_and_counts_its_cost(tmp_path: Path) -> None:
    ids = [uuid4(), uuid4(), uuid4()]
    e, seen = env(tmp_path, ids)
    await batch.run(args(tmp_path, "--budget", "2"), ids, e)
    n = len(seen)
    e2, seen2 = env(tmp_path, ids)
    await batch.run(args(tmp_path, "--budget", "3", "--resume"), ids, e2)
    assert len(seen2) == 4  # one more document (2 pages x 2 calls); the first's 2.0 counted
    assert n == 4 and len((tmp_path / "summary.jsonl").read_text().splitlines()) == 2


def test_an_existing_summary_without_resume_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "summary.jsonl").write_text("")
    with pytest.raises(SystemExit, match="--resume"):
        batch.check_fresh(args(tmp_path, "--budget", "1"))


async def test_dry_run_makes_no_model_call_and_says_the_alias_has_no_price(
    tmp_path: Path, capsys: Any
) -> None:
    ids = [uuid4()]
    e, seen = env(tmp_path, ids)
    await batch.run(args(tmp_path, "--budget", "1", "--dry-run"), ids, e)
    out = capsys.readouterr().out
    assert seen == [] and not (tmp_path / "summary.jsonl").exists()
    assert "documents: 1" in out and "pages: 2" in out and "calls: 4" in out
    assert "no price" in out


def test_the_batch_writes_nothing_to_the_database() -> None:
    src = Path(batch.__file__).read_text()
    assert "insert_legend_entries" not in src and "session.execute" not in src
    assert "insert_" not in src.replace("make_sink", "")


def _write(out: Path, lines: list[dict[str, Any]]) -> None:
    out.mkdir()
    (out / "summary.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))


def line(i: str, carrier: str, classes: int, rows: int, **kw: Any) -> dict[str, Any]:
    return {
        "document_id": i, "carrier": carrier, "pages": 2, "unread_pages": [], "rows": rows,
        "verified_classes": classes, "unverified": {}, "cost_usd": "1.5", **kw,
    }  # fmt: skip


def test_the_report_counts_speaks_two_ways_per_carrier(tmp_path: Path, capsys: Any) -> None:
    _write(tmp_path / "a", [
        line("d1", "C1", 2, 1, unverified={"no_line_of_business": 1}),
        line("d2", "C1", 3, 0, unread_pages=[1, 2], unverified={"heading_not_in_chunk": 2}),
        line("d3", "C2", 0, 0),
        {"document_id": "d4", "refused": "refused: x"},
    ])  # fmt: skip
    report.main([str(tmp_path / "a")])
    out = capsys.readouterr().out
    assert "documents read: 3  refused: 1  with unread pages: 1" in out
    assert "speaks (>=1 verified class): 2  (>=1 row): 1" in out
    assert "C1 classes=2/2 rows=1/2" in out and "C2 classes=0/1 rows=0/1" in out
    assert "no_line_of_business: 1" in out and "heading_not_in_chunk: 2" in out
    assert "pages unread: 2" in out and "cost_usd: 4.5" in out
    assert "levels are all unknown" in out


def test_the_report_compares_two_runs_per_document(tmp_path: Path, capsys: Any) -> None:
    _write(tmp_path / "a", [line("d1", "C", 1, 1), line("d2", "C", 1, 0), line("d3", "C", 0, 0)])
    _write(tmp_path / "b", [line("d1", "C", 1, 1), line("d2", "C", 0, 0), line("d3", "C", 1, 1)])
    report.main([str(tmp_path / "a"), str(tmp_path / "b")])
    out = capsys.readouterr().out
    assert "classes: both=1 only_run1=1 only_run2=1 neither=0" in out
    assert "rows: both=1 only_run1=0 only_run2=1 neither=1" in out
    assert "score" not in out.lower() and "rank" not in out.lower()
