"""`mark` entries (ADR 0058 option 1): one measured mark group of a document's table cells, confirmed to a
LEVEL by a named person exactly as a legend entry, and never given a line-of-business code.

Synthetic keys only ("mark glyph u2022 aa0000"); no carrier content.
"""

from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.confirmed_levels import level_table
from core.enrichment.legend_candidates import LegendCandidate
from tests.factories import GLOBAL, make_document, make_source

pytestmark = pytest.mark.integration
KEY = "mark glyph u2022 aa0000"


@pytest_asyncio.fixture
async def doc(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_document(s, GLOBAL, await make_source(s, GLOBAL))


async def test_a_mark_group_is_stored_confirmed_to_a_level_and_read_as_one(
    engines: Any, doc: UUID
) -> None:
    entry = LegendCandidate(
        2, "mark", None, False, KEY, "3 cells; e.g. p2 'Row one' under 'Column A'"
    )
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [entry]) == 1
        assert await legend.insert_legend_entries(s, doc, [entry]) == 0  # a repeat is a no-op
        (got,) = await legend.fetch_legend_entries(s, doc)
    assert got.kind == "mark" and got.level is None  # unknown until a person confirms it
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await legend.touch_confirm_legend_entry(s, got.entry_id, "target", "anurag",
                                                       ("anurag",)) == "confirmed"  # fmt: skip
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        table = level_table(await legend.fetch_legend_entries(s, doc), 0.9)
    assert table[(None, KEY)].level == "target"


async def test_a_mark_entry_never_takes_a_line_of_business_code(engines: Any, doc: UUID) -> None:
    entry = LegendCandidate(1, "mark", None, False, KEY, "1 cells")
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await legend.insert_legend_entries(s, doc, [entry])
        (got,) = await legend.fetch_legend_entries(s, doc)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        code = (
            await s.execute(text("SELECT lob_code FROM lines_of_business LIMIT 1"))
        ).scalar_one()
        assert await legend.touch_confirm_lob_entry(s, got.entry_id, code, "anurag",
                                                    ("anurag",)) == "wrong_kind"  # fmt: skip


async def test_an_unknown_kind_is_still_refused(engines: Any, doc: UUID) -> None:
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text("INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, "
                     "kind, wording, evidence) VALUES (gen_random_uuid(), :d, 'GLOBAL', 1, "
                     "'glyph', 'x', 'ev')"), {"d": doc},
            )  # fmt: skip
