"""The batch over a real stored document: it reads and saves files, and writes no table row."""

import json
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

import ops.read_documents_batch as batch
from core.config.settings import DbRole, Settings
from ops.read_document import load_document
from tests.integration.test_read_document_cli import STORE, Fake, counts, doc  # noqa: F401

pytestmark = pytest.mark.integration


async def test_the_batch_saves_the_reading_and_writes_no_row(
    engines: Any,
    settings: Settings,
    doc: UUID,  # noqa: F811
    tmp_path: Path,
) -> None:
    load = partial(load_document, engines[DbRole.SERVICE], STORE, settings)
    a = batch.parse([str(tmp_path), "--ids", "x", "--prompt", "sections-v2", "--budget", "1"])
    before = await counts(engines)
    assert await batch.run(a, [doc], batch.Env(Fake(), load, [], settings)) == 0  # type: ignore[arg-type]
    assert await counts(engines) == before  # DELTA 0 on every table, legend entries included
    saved = json.loads((tmp_path / "docs" / f"{doc}.json").read_text())
    assert saved["document_id"] == str(doc) and saved["pages"] and saved["unread_pages"] == []
    assert saved["parser_version"] == saved["stored_parser_version"]
