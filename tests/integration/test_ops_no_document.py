"""A registered source that is `active` and has never produced a document is a coverage gap, and it
looks fine (owner 2026-12-09): the third AmTrust source, `re_enrich_no_document`, was `active`. Its own
health, counted apart, so 132 sources later the number is the work."""

from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.g2c_read_helpers import new_chunks, new_document, read_env
from tests.integration.test_ops_view import mine, rows, source

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with read_env(settings, engines) as e:
        yield e


async def registered(env: Any, fmt: str = "pdf", status: str = "active") -> UUID:
    sid = await source(env, "GLOBAL", status, f"https://c.example/{uuid4().hex}.pdf")
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(text("UPDATE sources_registry SET expected_format = :f WHERE source_id = :s"),
                        {"f": fmt, "s": sid})  # fmt: skip
    return sid


async def test_an_active_registered_source_with_no_document_is_a_gap_of_its_own(env: Any) -> None:
    sid = await registered(env)
    (row,) = mine(await rows(env), sid)
    assert row["health"] == "no_document"


async def test_a_registered_source_that_has_a_document_is_no_longer_no_document(env: Any) -> None:
    """It has a document, so the gap is not "no document". It has no rows either, which is its own flag
    now (`no_rows`, ADR 0048): a document is not coverage."""
    sid = await registered(env)
    doc = await new_document(env["engines"], "GLOBAL", sid)
    await new_chunks(env["engines"], "GLOBAL", sid, doc, live=1)
    (row,) = mine(await rows(env), sid)
    assert row["health"] == "no_rows"


async def test_html_and_parked_keep_their_own_health_and_are_not_counted_twice(env: Any) -> None:
    html, parked = await registered(env, fmt="html"), await registered(env, status="parked")
    got = {r["source_id"]: r["health"] for r in mine(await rows(env), html, parked)}
    assert got == {str(html): "unsupported_format", str(parked): "parked"}


async def test_a_parked_source_with_a_document_and_no_rows_is_parked_not_no_rows(env: Any) -> None:
    """Owner 2026-12-09: the Chubb tool brochure is not an appetite document. A person parked it with a
    note, so it must not keep counting as `no_rows` (that count is the work; parked is a decision)."""
    sid = await registered(env, status="parked")
    doc = await new_document(env["engines"], "GLOBAL", sid)
    await new_chunks(env["engines"], "GLOBAL", sid, doc, live=1)
    (row,) = mine(await rows(env), sid)
    assert row["health"] == "parked"


async def test_the_gap_can_be_asked_for_by_name(env: Any) -> None:
    sid = await registered(env)
    names = {r["source_id"] for r in await rows(env, status="no_document")}
    assert str(sid) in names


async def test_an_html_source_with_a_document_is_read_like_any_other(env: Any) -> None:
    """`unsupported_format` is an html source we cannot read YET. Once a document came of it, it is
    judged by its rows (here: none, so `no_rows`), never left saying "unsupported" (owner 2026-12-10)."""
    sid = await registered(env, fmt="html")
    doc = await new_document(env["engines"], "GLOBAL", sid)
    await new_chunks(env["engines"], "GLOBAL", sid, doc, live=1)
    (row,) = mine(await rows(env), sid)
    assert row["health"] == "no_rows"
