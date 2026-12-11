"""ops.read_document (W3): a shadow read that stores only legend entries, level NULL. Synthetic text."""

import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

import core.ingest as ingest_mod
import ops.read_document as cli
from core.chunking import sections_schema
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.db.repositories.runs import insert_run
from core.llm.errors import OffSchemaError
from core.models.runs import Queue
from tests.factories import GLOBAL, make_document, make_source
from tests.ingest_helpers import MemStore, table_document

pytestmark = pytest.mark.integration
SECTIONS = json.dumps({"sections": [{"heading": "Column A", "classes": [{"label": "Row 1"}]}]})
LEGEND = json.dumps({"legend": [{"mark": "Row", "wording": "Row", "evidence": "Row 1"}]})
BANNED = json.dumps(
    {"legend": [{"mark": "Row", "wording": "Row", "evidence": "Row 1", "level": "target"}]}
)
STORE = MemStore()


class Fake:
    def __init__(self, legend_reply: str = LEGEND, bad_pages: tuple[int, ...] = ()) -> None:
        self.legend_reply, self.bad_pages = legend_reply, bad_pages

    async def llm_extract_page(
        self, system: str, data_text: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        is_sections = system == sections_schema.SYSTEM
        if not is_sections and self.legend_reply == BANNED:
            raise OffSchemaError("off schema")
        return schema.model_validate_json(SECTIONS if is_sections else self.legend_reply)


@pytest_asyncio.fixture
async def doc(engines: Any, monkeypatch: pytest.MonkeyPatch) -> UUID:
    d, analysis = table_document(6)
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda data: (d, analysis))
    monkeypatch.setattr(cli, "render_pages", lambda data, pages: {})
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL, "carrier_site")
        document = await make_document(s, GLOBAL, source)
        await insert_run(
            s, run_id=(rid := uuid4()), tenant_id=GLOBAL, queue=Queue.GLOBAL, trace_id=uuid4(),
            source_object_key="k", source_id=source,
        )  # fmt: skip
        await s.execute(
            text("UPDATE ingestion_runs SET outcome='ok', finished_at=now() WHERE run_id=:r"),
            {"r": rid},
        )
    await STORE.put(GLOBAL, "k", b"pdf")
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
    assert await go(doc, settings, Fake(), "--dry-run") == 0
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
    assert "Row 3" not in out and "Column B" not in out


def test_the_cli_names_no_model() -> None:
    src = Path(cli.__file__).read_text()
    assert not re.search(r"claude|gpt|bedrock|anthropic|openai|bakeoff|gemini|llama", src, re.I)
