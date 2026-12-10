"""The database side of the vector writer (migration 0021): one SQL function builds a vector row
from the LEDGER row, a scope column that cannot disagree with its array, and a confirm that will not
make a chunk live without its vector. Text is obviously synthetic."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.models.context import TenantContext
from tests.factories import make_carrier, make_chunk, make_document, make_source, make_tenant

pytestmark = pytest.mark.integration
VEC = "[0.1,0.2,0.3]"
WRITE = text("SELECT write_chunk_vector(:c, :v, 'ollama/bge-m3', 'e1', :lex, :ep)")
PROV = {
    "scope_resolution": {"value": "expanded"},
    "class_codes": {"value": ["NAICS:238160", "SIC:1731"]},
    "polarity": {"value": "target"},
}


async def world(engines: Any, **chunk: Any) -> tuple[str, UUID, UUID]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        carrier = await make_carrier(s)
        source = await make_source(s, tenant, "email", carrier)
        doc = await make_document(s, tenant, source)
        c = await make_chunk(s, tenant, source, doc, **{"provenance": PROV} | chunk)
    return tenant, source, c


async def write(engines: Any, tenant: str, chunk: UUID, epoch: int = 7) -> None:
    async with tenant_session(engines[DbRole.TENANT], TenantContext(tenant)) as s:
        await s.execute(WRITE, {"c": chunk, "v": VEC, "lex": "roofing gl preferred", "ep": epoch})


async def vector(engines: Any, chunk: UUID) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        rows = (
            await s.execute(
                text(
                    "SELECT embedding_model, embedding_version, tenant_id, jurisdictions,"
                    " scope_resolution, jurisdiction_mode, class_codes, appetite, authority_type,"
                    " authority_rank, corpus_epoch, carrier_id IS NOT NULL, tsv IS NOT NULL,"
                    " chunk_state, source_confirmed FROM vector_store WHERE chunk_id = :c"
                ),
                {"c": chunk},
            )
        ).all()
    return rows


async def test_a_vector_row_is_built_from_the_ledger_row_not_from_the_caller(engines: Any) -> None:
    tenant, _, chunk = await world(engines)
    await write(engines, tenant, chunk)
    (row,) = await vector(engines, chunk)
    assert row == (
        "ollama/bge-m3", "e1", tenant, ["US-TX"], "expanded", "explicit_inclusion",
        ["NAICS:238160", "SIC:1731"], "target", "carrier_to_agency", 50, 7, True, True, "live", True,
    )  # fmt: skip


async def test_an_unspecified_polarity_is_a_null_appetite_never_the_word_unknown(
    engines: Any,
) -> None:
    prov = PROV | {"polarity": {"value": "unspecified"}}
    tenant, _, chunk = await world(engines, provenance=prov)
    await write(engines, tenant, chunk)
    assert (await vector(engines, chunk))[0][7] is None


async def test_a_chunk_enrichment_never_decided_the_scope_of_cannot_get_a_vector(
    engines: Any,
) -> None:
    """NOT NULL with no default: a writer must decide, so a missing decision fails loudly."""
    tenant, _, chunk = await world(engines, provenance={})
    with pytest.raises(IntegrityError):
        await write(engines, tenant, chunk)
    assert await vector(engines, chunk) == []


@pytest.mark.parametrize(
    ("scope", "jurisdictions"),
    [("expanded", []), ("unknown", ["US-TX"]), ("blocked_on_reference", ["US-TX"]), ("maybe", [])],
)
async def test_the_scope_column_can_never_disagree_with_the_array(
    engines: Any, scope: str, jurisdictions: list[str]
) -> None:
    prov = PROV | {"scope_resolution": {"value": scope}}
    tenant, _, chunk = await world(
        engines,
        provenance=prov,
        jurisdictions=jurisdictions,
        mode="unknown" if not jurisdictions else "explicit_inclusion",
    )
    with pytest.raises(IntegrityError):
        await write(engines, tenant, chunk)


async def test_blocked_on_reference_is_a_row_with_an_empty_array_and_can_be_listed(
    engines: Any,
) -> None:
    """The work queue for the day a private_market value is verified."""
    prov = PROV | {"scope_resolution": {"value": "blocked_on_reference"}}
    tenant, _, chunk = await world(engines, provenance=prov, jurisdictions=[], mode="all_except")
    await write(engines, tenant, chunk)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        ids = (
            (
                await s.execute(
                    text(
                        "SELECT chunk_id FROM vector_store WHERE scope_resolution = 'blocked_on_reference' AND tenant_id = :t"
                    ),
                    {"t": tenant},
                )
            )
            .scalars()
            .all()
        )
    assert ids == [chunk]


async def test_a_missing_chunk_raises_instead_of_silently_writing_nothing(engines: Any) -> None:
    tenant, _, _ = await world(engines)
    with pytest.raises(DBAPIError, match="not found"):
        await write(engines, tenant, UUID("00000000-0000-4000-8000-000000000000"))


async def test_another_tenants_context_cannot_write_a_vector_for_my_chunk(engines: Any) -> None:
    mine, _, chunk = await world(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        other = await make_tenant(s)
    with pytest.raises(DBAPIError, match="not found"):  # row-level security hides the chunk
        await write(engines, other, chunk)


async def pending(engines: Any) -> tuple[str, UUID, UUID, UUID]:
    """A level-2 chunk awaiting confirmation that would replace a live one in the same slot."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        source = await make_source(s, tenant, "email")
        doc = await make_document(s, tenant, source)
        lineage = uuid4()  # a replacement carries its predecessor's lineage (apply._replace)
        old = await make_chunk(
            s, tenant, source, doc, slot_key="slot-1", provenance=PROV, lineage_id=lineage
        )
        new = await make_chunk(
            s, tenant, source, doc, slot_key="slot-1", provenance=PROV, state="quarantined",
            lineage_id=lineage,
            quarantine_reason="awaiting_human_confirmation",
        )  # fmt: skip
    await write(engines, tenant, old)
    return tenant, source, old, new


async def confirm(engines: Any, tenant: str, chunk: UUID, vec: str | None = VEC) -> str:
    async with tenant_session(engines[DbRole.API], TenantContext(tenant)) as s:
        return str(
            await s.scalar(
                text(
                    "SELECT review_confirm_chunk(:c, 'reviewer-a', :v, 'ollama/bge-m3', 'e1', :lex)"
                ),
                {"c": chunk, "v": vec, "lex": None if vec is None else "roofing"},
            )
        )


async def test_a_chunk_is_not_confirmed_live_without_its_vector(engines: Any) -> None:
    tenant, _, old, new = await pending(engines)
    assert await confirm(engines, tenant, new, vec=None) == "no_vector"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        states = dict(
            (
                await s.execute(
                    text("SELECT chunk_id, state FROM chunk_ledger WHERE tenant_id = :t"),
                    {"t": tenant},
                )
            ).all()
        )
    assert states == {old: "live", new: "quarantined"}  # nothing moved
    assert len(await vector(engines, old)) == 1 and await vector(engines, new) == []


async def test_confirming_makes_the_chunk_live_with_its_vector_in_one_step_and_retires_the_old(
    engines: Any,
) -> None:
    tenant, _, old, new = await pending(engines)
    assert await confirm(engines, tenant, new) == "ok"
    (row,) = await vector(engines, new)
    assert row[13] == "live" and row[14] is True and row[8] == "carrier_to_agency"
    assert await vector(engines, old) == []  # the predecessor's vector went first
    async with plain_session(engines[DbRole.SERVICE]) as s:
        epoch = await s.scalar(
            text("SELECT epoch FROM corpus_epochs WHERE scope_key = :t"), {"t": tenant}
        )
        state = await s.scalar(
            text("SELECT state FROM chunk_ledger WHERE chunk_id = :c"), {"c": old}
        )
    assert row[10] == epoch and state == "retired"  # the vector carries the epoch the confirm made


async def test_a_vector_the_database_refuses_leaves_the_chunk_unconfirmed(engines: Any) -> None:
    """A bad embedding (not a vector at all) rolls the whole confirm back: no half-confirmed chunk."""
    tenant, _, old, new = await pending(engines)
    with pytest.raises(DBAPIError):
        await confirm(engines, tenant, new, vec="not-a-vector")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert (
            await s.scalar(text("SELECT state FROM chunk_ledger WHERE chunk_id = :c"), {"c": new})
            == "quarantined"
        )
        assert (
            await s.scalar(text("SELECT state FROM chunk_ledger WHERE chunk_id = :c"), {"c": old})
            == "live"
        )
    assert len(await vector(engines, old)) == 1
