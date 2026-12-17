"""ops.read_document (W3): a shadow read that stores only legend entries, level NULL. Synthetic text."""

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

import core.chunking.parse as parse_mod
import core.ingest as ingest_mod
import ops.read_document as cli
from core.chunking import sections_schema
from core.chunking.version import versions_for
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.db.repositories.runs import insert_run
from core.db.repositories.spend import fetch_spend_by_trace
from core.enrichment.read_document import DocumentRead
from core.enrichment.sections_rows import SectionDrafts, SectionRow
from core.hashing.hashes import raw_hash
from core.llm.errors import OffSchemaError
from core.models.appetite import AppetiteDraft
from core.models.runs import Queue
from core.models.spend import SpendRecord
from ops.read_document_report import print_rows
from tests.factories import GLOBAL, make_document, make_source
from tests.ingest_helpers import MemStore, prose_document

pytestmark = pytest.mark.integration
SECTIONS = json.dumps(
    {"sections": [{"heading": "Section 1", "classes": [{"label": "Synthetic text 1"}]}]}
)
LEGEND = json.dumps(
    {"legend": [{"mark": "Synthetic", "wording": "Synthetic", "evidence": "Synthetic text 1"}]}
)
BANNED = json.dumps(
    {
        "legend": [
            {
                "mark": "Synthetic",
                "wording": "Synthetic",
                "evidence": "Synthetic text 1",
                "level": "target",
            }
        ]
    }
)
STORE = MemStore()


class Fake:
    def __init__(self, legend_reply: str = LEGEND, bad_pages: tuple[int, ...] = ()) -> None:
        self.legend_reply, self.bad_pages = legend_reply, bad_pages
        self.calls = 0

    async def llm_extract_page(
        self, system: str, data_text: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        self.calls += 1
        is_sections = system == sections_schema.SYSTEM
        if not is_sections and self.legend_reply == BANNED:
            raise OffSchemaError("off schema")
        return schema.model_validate_json(SECTIONS if is_sections else self.legend_reply)


@pytest_asyncio.fixture
async def doc(engines: Any, monkeypatch: pytest.MonkeyPatch) -> UUID:
    d = prose_document(6)
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: d)
    monkeypatch.setattr(parse_mod, "render_pages", lambda data, pages, dpi=100: {})
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL, "carrier_site")
        document = await make_document(s, GLOBAL, source)
        data = b"pdf" + str(document).encode()  # unique bytes: the shared DB refuses a twin (0029)
        await insert_run(
            s, run_id=(rid := uuid4()), tenant_id=GLOBAL, queue=Queue.GLOBAL, trace_id=uuid4(),
            source_object_key=f"k-{document}", source_id=source,
        )  # fmt: skip
        await s.execute(
            text(
                "UPDATE ingestion_runs SET outcome='ok', finished_at=now(), parser_version=:p "
                "WHERE run_id=:r"
            ),
            {"r": rid, "p": versions_for(d).parser},
        )
        await s.execute(
            text("UPDATE documents SET raw_hash=:h WHERE document_id=:d"),
            {"h": raw_hash(data), "d": document},
        )
    await STORE.put(GLOBAL, f"k-{document}", data)
    return document


async def go(doc: UUID, settings: Settings, gw: Fake, *flags: str) -> int:
    return await cli.run(cli.parse([str(doc), *flags]), gw, STORE, settings)


async def counts(engines: Any) -> dict[str, int]:
    """Row count of EVERY table in the schema: the run may change only the legend table."""
    async with plain_session(engines[DbRole.OWNER]) as s:
        names = (await s.scalars(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))).all()  # fmt: skip
        return {n: int(await s.scalar(text(f'SELECT count(*) FROM "{n}"')) or 0) for n in names}


async def stored(engines: Any, doc: UUID) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.fetch_legend_entries(s, doc)


async def test_entries_are_stored_with_a_null_level_and_no_chunk_or_row_is_written(
    engines: Any, settings: Settings, doc: UUID
) -> None:
    before = await counts(engines)
    assert await go(doc, settings, Fake()) == 0
    after = await counts(engines)
    assert after == before | {"document_legend_entries": before["document_legend_entries"] + 2}
    rows = await stored(engines, doc)
    assert {r.kind for r in rows} == {"legend", "heading"}
    assert all(r.level is None and r.confirmed_by is None for r in rows)


async def test_a_model_reply_naming_a_level_stores_nothing_for_that_page(
    engines: Any, settings: Settings, doc: UUID
) -> None:
    await go(doc, settings, Fake(BANNED))
    assert [r for r in await stored(engines, doc) if r.kind == "legend"] == []


async def test_a_second_run_does_not_duplicate_entries(
    engines: Any, settings: Settings, doc: UUID
) -> None:
    await go(doc, settings, Fake())
    first = len(await stored(engines, doc))
    assert first > 0 and await go(doc, settings, Fake()) == 0
    assert len(await stored(engines, doc)) == first


async def test_dry_run_stores_nothing(engines: Any, settings: Settings, doc: UUID) -> None:
    assert await go(doc, settings, Fake(), "--no-store") == 0
    assert await stored(engines, doc) == []


async def test_exit_code_is_2_when_a_page_is_unread_and_the_read_pages_are_still_stored(
    engines: Any, settings: Settings, doc: UUID
) -> None:
    assert await go(doc, settings, Fake(BANNED)) == 2
    assert [r.kind for r in await stored(engines, doc)] == ["heading"]  # the sections read stood


async def test_the_cli_prints_counts_and_never_chunk_text(
    settings: Settings, doc: UUID, capsys: Any
) -> None:
    await go(doc, settings, Fake())
    out = capsys.readouterr().out
    assert "counts:" in out and "reader_version:" in out and "unread_pages: []" in out
    assert "Synthetic text 3" not in out and "Section 2" not in out
    assert "page=" not in out and "kind=" not in out  # no rows, no legend lines without the flag


def test_the_cli_names_no_model() -> None:
    src = Path(cli.__file__).read_text()
    assert not re.search(r"claude|gpt|bedrock|anthropic|openai|bakeoff|gemini|llama", src, re.I)


async def test_bytes_whose_hash_is_not_the_documents_are_refused_before_any_call(
    engines: Any, settings: Settings, doc: UUID, capsys: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE documents SET raw_hash='0123456789abcdef' WHERE document_id=:d"),
            {"d": doc},
        )
    gw = Fake()
    assert await go(doc, settings, gw) == 1
    assert gw.calls == 0
    assert "refused: the stored bytes are not this document's" in capsys.readouterr().out


async def test_a_parser_version_that_differs_from_the_stored_one_is_warned_loudly(
    engines: Any, settings: Settings, doc: UUID, capsys: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "UPDATE ingestion_runs SET parser_version='old/0+c0' WHERE source_id = "
                "(SELECT source_id FROM documents WHERE document_id=:d)"
            ),
            {"d": doc},
        )
    assert await go(doc, settings, Fake()) == 0
    cap = capsys.readouterr()
    assert "WARNING: PARSER VERSION DIFFERS" in cap.out
    assert "WARNING: PARSER VERSION DIFFERS" in cap.err


async def test_the_parser_version_is_printed_with_the_stored_one(
    settings: Settings, doc: UUID, capsys: Any
) -> None:
    await go(doc, settings, Fake())
    cap = capsys.readouterr()
    assert re.search(r"^parser_version: \S+$", cap.out, re.M)
    assert re.search(r"^stored_parser_version: \S+$", cap.out, re.M)
    assert "WARNING" not in cap.out and "WARNING" not in cap.err  # same version: quiet


async def test_spend_is_persisted_for_every_gateway_record(engines: Any) -> None:
    trace = uuid4()  # llm_spend is row-secured: read it by trace through the repository
    recs = [
        SpendRecord(uuid4(), GLOBAL, trace, "extract", "m", 1, 2, Decimal("0.01"), "USD")
        for _ in range(3)
    ]

    async def n() -> int:
        async with plain_session(engines[DbRole.SERVICE]) as s:
            return len(await fetch_spend_by_trace(s, trace))

    before = await n()
    sink = cli.make_sink(engines[DbRole.SERVICE])
    for r in recs:
        await sink(r)
    assert await n() == before + 3


async def test_show_rows_prints_rows_and_legend_entries_only_with_the_flag(
    settings: Settings, doc: UUID, capsys: Any
) -> None:
    await go(doc, settings, Fake())
    assert "class=" not in capsys.readouterr().out
    await go(doc, settings, Fake(), "--show-rows")
    out = capsys.readouterr().out
    assert re.search(r"^page=\d+ kind=legend mark=Synthetic hint=\S+ wording=Synthetic$", out, re.M)
    # the CLI reads with no line of business, so it yields no rows (NO_LINE); the row line is checked
    # on in-memory objects with fictitious ids: de-duplicated across chunks of one page
    draft = AppetiteDraft("lob-1", "class-A", "unknown", "raw", 0.5, "ev", 3)
    drafts = SectionDrafts(rows=(SectionRow(draft, "no_key", "Head", None),))
    read = DocumentRead(((None, drafts), (None, drafts)), (), (), {}, {}, "v")  # type: ignore[arg-type]
    print_rows(read)
    line = "page=3 class=class-A lob=lob-1 level=unknown why=no_key source=None heading=Head"
    assert capsys.readouterr().out == line + "\n"


def test_no_dry_run_flag_exists() -> None:
    with pytest.raises(SystemExit):
        cli.parse([str(uuid4()), "--dry-run"])


async def test_show_rows_prints_rows_with_an_unmapped_line_and_stores_no_row(
    engines: Any, settings: Settings, doc: UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    before = await counts(engines)
    assert await go(doc, settings, Fake(), "--show-rows", "--no-store", "--lobs", "unmapped") == 0
    out = capsys.readouterr().out
    assert "lob=unmapped" in out and "class=Synthetic text 1" in out
    assert await counts(engines) == before  # DELTA 0: nothing is stored


async def test_lobs_given_by_the_owner_are_used_for_the_rows_and_stored_nowhere(
    engines: Any, settings: Settings, doc: UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    before = await counts(engines)
    await go(doc, settings, Fake(), "--show-rows", "--no-store", "--lobs", "Line A, Line B")
    out = capsys.readouterr().out
    assert "lob=Line A" in out and "lob=Line B" in out and "lob=unmapped" not in out
    assert await counts(engines) == before
