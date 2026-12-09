"""Invariants 10 and 19 on the ingest path (docs/13, phase H list; due because the level-2 code is
live). Pure: no database. NEVER DELETED."""

import pytest

from core.ingest import IngestRefused, authority_for
from core.models.ingest import IncomingChunk, initial_state

pytestmark = pytest.mark.isolation


def _chunk(**over: object) -> IncomingChunk:
    base = dict(
        chunk_hash="h", slot_key="s", stable_path="p", display_path="p", ordinal=0, text="t",
        token_count=1, chunk_kind="prose", authority_type="carrier_to_agency",
        jurisdiction_mode="unknown", jurisdictions=(),
        provenance={"scope_resolution": {"value": "unknown"}},
    )  # fmt: skip
    return IncomingChunk(**(base | over))  # type: ignore[arg-type]


def test_level2_unconfirmed_is_quarantined() -> None:
    """Everything else about the chunk is fine, it has its vector, and it still is not live."""
    assert initial_state(_chunk(), True) == ("quarantined", "awaiting_human_confirmation")
    assert initial_state(_chunk(authority_type="carrier_published"), True) == ("live", None)


def test_level2_never_auto_promotes_to_global() -> None:
    """No source type of an agency run reaches `carrier_published`, the authority GLOBAL content has:
    the only authority a tenant run can be given is carrier_to_agency, or a refusal."""
    for source_type in ("email", "upload", "carrier_site", "other", "sop"):
        try:
            got = authority_for("agy_acme", source_type)
        except IngestRefused:
            continue
        assert got == "carrier_to_agency", source_type
