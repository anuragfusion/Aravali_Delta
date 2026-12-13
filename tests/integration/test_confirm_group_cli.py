"""ops.confirm_legend queue / confirm-group (ADR 0054): one human confirms a wording for every
document of a carrier at once, each entry by its own definer-function call. Synthetic wordings,
carriers and levels only: TEST values that say nothing about any real document."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.legend_candidates import LegendCandidate
from core.models.ids import uuid7
from ops.confirm_legend import parse, run
from tests.factories import GLOBAL, make_document, make_source

pytestmark = pytest.mark.integration


async def carrier(s: Any, name: str) -> UUID:
    cid = uuid7()
    await s.execute(text("INSERT INTO carriers (carrier_id, name, country) VALUES (:c, :n, 'US')"),
                    {"c": cid, "n": name})  # fmt: skip
    return cid


async def doc_with(engines: Any, name: str | None, *cands: LegendCandidate) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        cid = await carrier(s, name) if name else None
        doc = await make_document(s, GLOBAL, await make_source(s, GLOBAL, "carrier_site", cid))
        await legend.insert_legend_entries(s, doc, list(cands))
    return doc


def heading(wording: str, page: int = 1) -> LegendCandidate:
    return LegendCandidate(page, "heading", None, False, wording, f"Heading: {wording}")


async def entries(engines: Any, doc: UUID) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.fetch_legend_entries(s, doc)


def names() -> tuple[str, str, str]:
    u = uuid7().hex[-8:]
    return f"carrier-a-{u}", f"carrier-b-{u}", f"wording-{u}"


def group(wording: str, *rest: str) -> list[str]:
    return ["confirm-group", "heading", wording, *rest]


def test_confirm_group_without_a_carrier_is_refused() -> None:
    with pytest.raises(SystemExit) as exc:
        parse(group("heading-1", "target", "--reviewer", "anurag"))
    assert exc.value.code != 0
    with pytest.raises(SystemExit):  # both is no clearer than neither
        parse(
            group("heading-1", "target", "--reviewer", "anurag", "--carrier", "x", "--all-carriers")
        )


async def test_confirm_group_confirms_every_entry_of_the_group_each_by_its_own_call(
    settings: Settings, engines: Any, capsys: Any
) -> None:
    a, _, w = names()
    d1 = await doc_with(engines, a, heading(w), heading(f"{w} other"))
    d2 = await doc_with(engines, a, heading(w.upper() + ":", page=3))
    argv = group(w, "acceptable", "--carrier", a, "--reviewer", "anurag")
    assert await run(parse(argv), settings) == 0
    out = capsys.readouterr().out
    assert "confirmed 2 entries on 2 documents" in out and str(d1) in out and str(d2) in out
    got = [e for d in (d1, d2) for e in await entries(engines, d)]
    done = [e for e in got if e.level is not None]
    assert {(e.level, e.confirmed_by) for e in done} == {("acceptable", "anurag")} and len(
        done
    ) == 2
    assert [e.wording for e in got if e.level is None] == [f"{w} other"]


async def test_confirm_group_across_carriers_needs_all_carriers(
    settings: Settings, engines: Any
) -> None:
    a, b, w = names()
    da, db = await doc_with(engines, a, heading(w)), await doc_with(engines, b, heading(w))
    assert (
        await run(parse(group(w, "target", "--carrier", a, "--reviewer", "anurag")), settings) == 0
    )
    assert (await entries(engines, da))[0].level == "target"
    assert (await entries(engines, db))[0].level is None  # another carrier: not the same statement
    assert (
        await run(parse(group(w, "target", "--all-carriers", "--reviewer", "anurag")), settings)
        == 0
    )
    assert (await entries(engines, db))[0].level == "target"


async def test_confirm_group_never_changes_a_confirmed_entry(
    settings: Settings, engines: Any, capsys: Any
) -> None:
    a, _, w = names()
    d1, d2 = await doc_with(engines, a, heading(w)), await doc_with(engines, a, heading(w))
    (first,) = await entries(engines, d1)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        out = await legend.touch_confirm_legend_entry(
            s, first.entry_id, "target", "anurag", ["anurag"]
        )
        assert out == "confirmed"
    (before,) = await entries(engines, d1)
    assert (
        await run(parse(group(w, "declined", "--carrier", a, "--reviewer", "anurag")), settings)
        == 0
    )
    assert "confirmed 1 entries on 1 documents" in capsys.readouterr().out
    assert await entries(engines, d1) == [before]  # level, confirmed_by and confirmed_at unchanged
    assert (await entries(engines, d2))[0].level == "declined"
    assert (
        await run(parse(group(w, "declined", "--carrier", a, "--reviewer", "anurag")), settings)
        == 1
    )
    assert "no unconfirmed entry" in capsys.readouterr().out


async def test_confirm_group_by_a_reviewer_outside_the_allowlist_is_refused(
    settings: Settings, engines: Any, capsys: Any
) -> None:
    a, _, w = names()
    d = await doc_with(engines, a, heading(w))
    argv = group(w, "target", "--carrier", a, "--reviewer", "someone-else")
    assert await run(parse(argv), settings) == 1
    assert "legend_confirmers" in capsys.readouterr().out
    assert (await entries(engines, d))[0].level is None


async def test_confirm_group_refuses_a_bad_value_and_an_unknown_code_writes_nothing(
    settings: Settings, engines: Any, capsys: Any
) -> None:
    a, _, w = names()
    lob = LegendCandidate(1, "lob", None, False, w, f"Section: {w}")
    d1, d2 = await doc_with(engines, a, heading(w), lob), await doc_with(engines, a, lob)
    bad_level = group(w, "not-a-level", "--carrier", a, "--reviewer", "anurag")
    assert await run(parse(bad_level), settings) == 1
    async with plain_session(engines[DbRole.SERVICE]) as s:
        code = str(
            await s.scalar(text("SELECT lob_code FROM lines_of_business ORDER BY 1 LIMIT 1"))
        )
    lob_argv = [
        "confirm-group",
        "lob",
        w,
        code,
        "ZZZ_NOT_A_LINE",
        "--carrier",
        a,
        "--reviewer",
        "anurag",
    ]
    capsys.readouterr()
    assert await run(parse(lob_argv), settings) == 1
    assert "lines_of_business" in capsys.readouterr().out
    assert all([e.confirmed_by is None for d in (d1, d2) for e in await entries(engines, d)])
    lob_argv.remove("ZZZ_NOT_A_LINE")
    assert await run(parse(lob_argv), settings) == 0  # both documents' lob entries, one code each
    assert [e.code for d in (d1, d2) for e in await entries(engines, d) if e.kind == "lob"] == [
        code
    ] * 2


async def test_the_queue_shows_only_the_latest_live_document_of_a_source(
    settings: Settings, engines: Any, capsys: Any
) -> None:
    a, _, w = names()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src = await make_source(s, GLOBAL, "carrier_site", await carrier(s, a))
        old = await make_document(s, GLOBAL, src)
        new = uuid7()
        await s.execute(
            text(
                "INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, revision,"
                " fetched_at) VALUES (:d, 'GLOBAL', :s, :h, 'c', 2, now())"
            ),
            {"d": new, "s": src, "h": f"r-{new}"},
        )
        await s.execute(text("UPDATE documents SET superseded_by = :n WHERE document_id = :o"),
                        {"n": new, "o": old})  # fmt: skip
        await legend.insert_legend_entries(s, old, [heading(f"{w} old")])
        await legend.insert_legend_entries(s, new, [heading(w, page=4)])
    capsys.readouterr()
    assert await run(parse(["queue", "--carrier", a]), settings) == 0
    out = capsys.readouterr().out
    with capsys.disabled():
        print(out)  # shown with -s: the sample the report quotes
    assert f"'{w}'" in out and f"{w} old" not in out and "p4" in out
    assert await run(parse(["queue", "--carrier", a, "--kind", "legend"]), settings) == 0
    assert w not in capsys.readouterr().out
