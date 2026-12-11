"""ops.confirm_legend (ADR 0050): the human's two commands. Synthetic text only."""

from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.legend_candidates import LegendCandidate
from ops.confirm_legend import parse, run
from tests.factories import GLOBAL, make_document, make_source

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def entry(engines: Any) -> tuple[UUID, UUID]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        doc = await make_document(s, GLOBAL, await make_source(s, GLOBAL))
        cand = LegendCandidate(1, "legend", "*", False, "status-1", "Legend: * = status-1")
        await legend.insert_legend_entries(s, doc, [cand])
        return doc, (await legend.fetch_legend_entries(s, doc))[0].entry_id


async def stored(engines: Any, doc: UUID) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return (await legend.fetch_legend_entries(s, doc))[0]


def confirm_argv(e: UUID, who: str = "anurag") -> list[str]:
    return ["confirm", str(e), "target", "--reviewer", who]


async def test_the_cli_confirms_an_unconfirmed_entry(
    settings: Settings, engines: Any, entry: tuple[UUID, UUID], capsys: Any
) -> None:
    doc, e = entry
    assert await run(parse(confirm_argv(e)), settings) == 0
    assert "confirmed" in capsys.readouterr().out
    row = await stored(engines, doc)
    assert (row.level, row.confirmed_by) == ("target", "anurag")


async def test_the_cli_refuses_a_reviewer_outside_the_allowlist_and_writes_nothing(
    settings: Settings, engines: Any, entry: tuple[UUID, UUID], capsys: Any
) -> None:
    doc, e = entry
    assert await run(parse(confirm_argv(e, "someone-else")), settings) != 0
    assert "legend_confirmers" in capsys.readouterr().out
    assert (await stored(engines, doc)).level is None


async def test_the_cli_refuses_to_confirm_twice(
    settings: Settings, engines: Any, entry: tuple[UUID, UUID], capsys: Any
) -> None:
    doc, e = entry
    assert await run(parse(confirm_argv(e)), settings) == 0
    assert await run(parse(["confirm", str(e), "declined", "--reviewer", "anurag"]), settings) != 0
    assert "already_confirmed" in capsys.readouterr().out
    assert (await stored(engines, doc)).level == "target"


def test_the_cli_requires_a_reviewer() -> None:
    with pytest.raises(SystemExit) as exc:
        parse(["confirm", str(UUID(int=1)), "target"])
    assert exc.value.code != 0


async def test_the_cli_lists_an_unconfirmed_entry_as_unconfirmed(
    settings: Settings, entry: tuple[UUID, UUID], capsys: Any
) -> None:
    doc, e = entry
    assert await run(parse(["list", str(doc)]), settings) == 0
    out = capsys.readouterr().out
    assert str(e) in out and "unconfirmed" in out and "status-1" in out
