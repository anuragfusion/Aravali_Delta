"""Carry-forward regression (ADR 0050 addendum): a reissued document starts with NO confirmation; a
named human may confirm what he confirmed on the old revision, in one command. Synthetic text only.
"""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.legend_candidates import LegendCandidate
from core.models.ids import uuid7
from ops.carry_forward import apply_carry, propose_for
from tests.factories import GLOBAL, make_source, make_tenant

pytestmark = pytest.mark.integration
ALLOWED = ("anurag",)
LEGENDS = [
    (f"status-{i}", lvl) for i, lvl in enumerate(["target", "restricted", "declined", "acceptable"])
]
LOBS = [f"printed-line-{i}" for i in range(6)]


def cand(kind: str, wording: str, mark: str | None = None) -> LegendCandidate:
    return LegendCandidate(1, kind, mark, False, wording, f"p1: {wording}")


async def revision(engines: Any, source: UUID, rev: int, tenant: str = GLOBAL) -> UUID:
    doc = uuid7()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, "
                 "revision, fetched_at) VALUES (:d, :t, :s, :rh, 'c', :r, now())"),
            {"d": doc, "t": tenant, "s": source, "rh": f"r-{doc}", "r": rev},
        )  # fmt: skip
    return doc


async def entries(engines: Any, doc: UUID, cs: list[LegendCandidate]) -> None:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await legend.insert_legend_entries(s, doc, cs)


async def by_wording(engines: Any, doc: UUID) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return {e.wording: e for e in await legend.fetch_legend_entries(s, doc)}


async def confirm_old(engines: Any, doc: UUID, code: str) -> None:
    """The old revision, confirmed the normal way by a named human."""
    got = await by_wording(engines, doc)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for w, lvl in LEGENDS:
            await legend.touch_confirm_legend_entry(s, got[w].entry_id, lvl, "anurag", ALLOWED)
        for w in LOBS:
            await legend.touch_confirm_lob_entry(s, got[w].entry_id, code, "anurag", ALLOWED)


@pytest.fixture
async def code(engines: Any) -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return str(
            await s.scalar(text("SELECT lob_code FROM lines_of_business ORDER BY 1 LIMIT 1"))
        )


@pytest.fixture
async def old_and_source(engines: Any, code: str) -> tuple[UUID, UUID]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL)
    old = await revision(engines, source, 1)
    await entries(
        engines, old, [cand("legend", w, "*") for w, _ in LEGENDS] + [cand("lob", w) for w in LOBS]
    )
    await confirm_old(engines, old, code)
    return old, source


async def propose_list(engines: Any, doc: UUID) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await propose_for(s, doc)


async def test_the_final_outcome_of_a_reissue_80_percent_unchanged(
    engines: Any, old_and_source: tuple[UUID, UUID], code: str
) -> None:
    _, source = old_and_source
    new = await revision(engines, source, 2)
    same = [cand("legend", w.upper() + " ", "*") for w, _ in LEGENDS[:3]] + [
        cand("lob", w) for w in LOBS[:5]
    ]
    changed = [cand("legend", "status-3 reworded", "*"), cand("lob", "printed-line-5 and more")]
    await entries(engines, new, same + changed)
    assert not [e for e in (await by_wording(engines, new)).values() if e.confirmed_by]  # none yet
    proposals = await propose_list(engines, new)
    assert len(proposals) == 8
    async with plain_session(engines[DbRole.SERVICE]) as s:
        done = await apply_carry(s, new, "anurag", ALLOWED)
    assert done == {"confirmed": 8}
    got = list((await by_wording(engines, new)).values())
    assert sum(e.confirmed_by == "anurag" for e in got) == 8
    wanted = dict(LEGENDS)
    for e in got:
        if e.kind == "legend" and e.confirmed_by:
            assert e.level == wanted[e.wording.strip().lower()]  # 0 wrong levels
        if e.kind == "lob" and e.confirmed_by:
            assert e.code == code
    assert sorted(e.wording for e in got if not e.confirmed_by) == [
        "printed-line-5 and more",
        "status-3 reworded",
    ]


async def test_list_writes_nothing_and_ingest_never_confirms_a_carried_entry(
    engines: Any, old_and_source: tuple[UUID, UUID]
) -> None:
    """A reissue ingest inserts the entries; `propose_for` only reads. Still 0 confirmed."""
    _, source = old_and_source
    new = await revision(engines, source, 2)
    await entries(engines, new, [cand("lob", w) for w in LOBS])
    assert len(await propose_list(engines, new)) == len(LOBS)
    assert not [e for e in (await by_wording(engines, new)).values() if e.confirmed_by or e.code]


async def test_apply_refuses_a_non_confirmer_and_writes_nothing(
    engines: Any, old_and_source: tuple[UUID, UUID]
) -> None:
    _, source = old_and_source
    new = await revision(engines, source, 2)
    await entries(engines, new, [cand("lob", w) for w in LOBS])
    for who in ("", "   ", "model-x"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            assert await apply_carry(s, new, who, ALLOWED) == {"not_allowed": len(LOBS)}
    assert not [e for e in (await by_wording(engines, new)).values() if e.confirmed_by]


async def test_apply_is_idempotent(engines: Any, old_and_source: tuple[UUID, UUID]) -> None:
    _, source = old_and_source
    new = await revision(engines, source, 2)
    await entries(engines, new, [cand("lob", w) for w in LOBS])
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await apply_carry(s, new, "anurag", ALLOWED) == {"confirmed": len(LOBS)}
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await apply_carry(s, new, "anurag", ALLOWED) == {}  # nothing left to propose


async def test_another_source_with_the_same_wording_gets_no_proposal(
    engines: Any, old_and_source: tuple[UUID, UUID]
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        other = await make_source(s, GLOBAL)
    new = await revision(engines, other, 2)
    await entries(engines, new, [cand("lob", w) for w in LOBS])
    assert await propose_list(engines, new) == []


async def test_a_tenant_document_gets_no_proposal(
    engines: Any, old_and_source: tuple[UUID, UUID]
) -> None:
    _, source = old_and_source
    assert await propose_list(engines, uuid7()) == []  # no such document: nothing, not an error
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        tenant_source = await make_source(s, tenant)
    tenant_doc = await revision(engines, tenant_source, 2, tenant=tenant)
    assert await propose_list(engines, tenant_doc) == []
    assert source


async def test_old_confirmations_that_disagree_give_no_proposal(engines: Any, code: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL)
        other_code = str(
            await s.scalar(text("SELECT lob_code FROM lines_of_business ORDER BY 1 DESC LIMIT 1"))
        )
    if other_code == code:
        pytest.skip("the reference table has one code only")
    r1, r2 = await revision(engines, source, 1), await revision(engines, source, 2)
    for doc, c in ((r1, code), (r2, other_code)):
        await entries(engines, doc, [cand("lob", "printed-line-0")])
        e = (await by_wording(engines, doc))["printed-line-0"]
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await legend.touch_confirm_lob_entry(s, e.entry_id, c, "anurag", ALLOWED)
    r3 = await revision(engines, source, 3)
    await entries(engines, r3, [cand("lob", "printed-line-0")])
    assert await propose_list(engines, r3) == []
