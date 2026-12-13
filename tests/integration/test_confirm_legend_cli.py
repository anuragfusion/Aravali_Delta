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


# --- kind 'lob' (ADR 0050 addendum): the value is a code, validated only by the database ---
LOB_CAND = LegendCandidate(1, "lob", None, False, "printed-line-1", "Section: printed-line-1")


@pytest_asyncio.fixture
async def lob_entry(engines: Any) -> tuple[UUID, UUID]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        doc = await make_document(s, GLOBAL, await make_source(s, GLOBAL))
        await legend.insert_legend_entries(s, doc, [LOB_CAND])
        return doc, (await legend.fetch_legend_entries(s, doc))[0].entry_id


async def a_real_code(engines: Any) -> str:
    from sqlalchemy import text

    async with plain_session(engines[DbRole.SERVICE]) as s:
        return str(
            await s.scalar(text("SELECT lob_code FROM lines_of_business ORDER BY 1 LIMIT 1"))
        )


async def test_the_cli_confirms_a_lob_with_a_code_and_a_level_for_a_legend_entry(
    settings: Settings, engines: Any, entry: tuple[UUID, UUID], lob_entry: tuple[UUID, UUID],
    capsys: Any,
) -> None:  # fmt: skip
    code = await a_real_code(engines)
    ldoc, le = lob_entry
    assert await run(parse(["confirm", str(le), code, "--reviewer", "anurag"]), settings) == 0
    row = await stored(engines, ldoc)
    assert (row.code, row.level, row.confirmed_by) == (code, None, "anurag")
    doc, e = entry
    assert await run(parse(confirm_argv(e)), settings) == 0
    row = await stored(engines, doc)
    assert (row.level, row.code) == ("target", None)
    assert await run(parse(["list", str(ldoc)]), settings) == 0
    out = capsys.readouterr().out
    assert "lob" in out and code in out


async def test_the_cli_refuses_an_unknown_code_with_one_line_and_nonzero_exit(
    settings: Settings, engines: Any, lob_entry: tuple[UUID, UUID], capsys: Any
) -> None:
    doc, e = lob_entry
    capsys.readouterr()
    argv = ["confirm", str(e), "ZZZ_NOT_A_LINE", "--reviewer", "anurag"]
    assert await run(parse(argv), settings) != 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "lines_of_business" in out[0] and "SELECT" not in out[0]
    assert (await stored(engines, doc)).code is None


async def test_the_allowlist_applies_to_a_lob_confirmation(
    settings: Settings, engines: Any, lob_entry: tuple[UUID, UUID], capsys: Any
) -> None:
    doc, e = lob_entry
    code = await a_real_code(engines)
    assert await run(parse(["confirm", str(e), code, "--reviewer", "someone-else"]), settings) != 0
    assert "legend_confirmers" in capsys.readouterr().out
    assert (await stored(engines, doc)).code is None


async def test_the_cli_says_no_such_entry_for_an_unknown_entry(
    settings: Settings, capsys: Any
) -> None:
    capsys.readouterr()
    argv = ["confirm", str(UUID(int=12345)), "not-a-level", "--reviewer", "anurag"]
    assert await run(parse(argv), settings) == 1
    assert capsys.readouterr().out.strip() == "refused: no such entry"


async def test_the_cli_names_the_code_problem_only_for_the_code_fk(
    settings: Settings, engines: Any, lob_entry: tuple[UUID, UUID], capsys: Any
) -> None:
    from unittest.mock import patch

    from sqlalchemy.exc import IntegrityError

    doc, e = lob_entry
    capsys.readouterr()
    argv = ["confirm", str(e), "ZZZ_NOT_A_LINE", "--reviewer", "anurag"]
    assert await run(parse(argv), settings) == 1  # the real FK violation
    assert "is not a code in lines_of_business" in capsys.readouterr().out
    # any other integrity error must not be blamed on the code
    boom = IntegrityError("stmt", {}, Exception("some other check"))
    with patch("ops.confirm_legend.touch_confirm_lob_entry", side_effect=boom):
        assert await run(parse(argv), settings) == 1
    out = capsys.readouterr().out.strip()
    assert out == "refused: the database refused this value"
    assert (await stored(engines, doc)).code is None


async def test_the_cli_confirms_a_lob_with_several_codes_once(
    settings: Settings, engines: Any, lob_entry: tuple[UUID, UUID]
) -> None:
    """Migration 0043: one printed line, several codes (test codes read from the reference table)."""
    from sqlalchemy import text

    async with plain_session(engines[DbRole.SERVICE]) as s:
        codes = list((await s.execute(
            text("SELECT lob_code FROM lines_of_business ORDER BY 1 LIMIT 2")
        )).scalars().all())  # fmt: skip
    ldoc, le = lob_entry
    argv = ["confirm", str(le), *codes, "--reviewer", "anurag"]
    assert await run(parse(argv), settings) == 0
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = await legend.fetch_confirmed_lob_codes(s, ldoc)
    assert got == {(1, "printed-line-1"): tuple(sorted(codes))}
    assert await run(parse(argv), settings) == 1  # set once
    bad = ["confirm", str(le), codes[0], "ZZZ_NOT_A_LINE", "--reviewer", "anurag"]
    assert await run(parse(bad), settings) == 1


async def test_the_cli_refuses_several_levels_for_a_legend_entry(
    settings: Settings, engines: Any, entry: tuple[UUID, UUID]
) -> None:
    doc, e = entry
    argv = ["confirm", str(e), "target", "declined", "--reviewer", "anurag"]
    assert await run(parse(argv), settings) == 1
    assert (await stored(engines, doc)).level is None
