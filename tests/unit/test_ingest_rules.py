"""Rules the ingest job applies before it touches a document."""

import pytest

from core.chunking.version import CHUNKER_VERSION, versions_for
from core.hashing.normalise import NORMALISER_VERSION
from core.ingest import IngestRefused, authority_for
from tests.ingest_helpers import table_document

pytestmark = pytest.mark.unit


def test_a_global_run_is_carrier_published_whatever_the_source_type() -> None:
    for source_type in ("carrier_site", "upload", "email", "other"):
        assert authority_for("GLOBAL", source_type) == "carrier_published"


def test_a_tenant_email_is_what_the_carrier_told_this_agency() -> None:
    assert authority_for("agy_acme", "email") == "carrier_to_agency"


@pytest.mark.parametrize("source_type", ["upload", "carrier_site", "other"])
def test_a_tenant_source_that_could_be_an_sop_or_a_public_pdf_gets_no_authority(
    source_type: str,
) -> None:
    """Never guessed: an agency's own SOP is rank 100, a carrier's public PDF is rank 10."""
    with pytest.raises(IngestRefused) as refusal:
        authority_for("agy_acme", source_type)
    assert refusal.value.code == f"unsupported_authority: {source_type}"


def test_a_run_is_stamped_with_both_the_parser_and_the_normaliser_version() -> None:
    doc, _ = table_document(2)
    v = versions_for(doc)
    assert v.parser.endswith(f"+{CHUNKER_VERSION}") and doc.parser in v.parser
    assert v.normaliser == NORMALISER_VERSION
    assert v.parser != v.normaliser


def _chunk(**over: object):  # type: ignore[no-untyped-def]
    from core.models.ingest import IncomingChunk

    base = dict(
        chunk_hash="h", slot_key="s", stable_path="p", display_path="p", ordinal=0, text="t",
        token_count=1, chunk_kind="prose", authority_type="carrier_published",
        jurisdiction_mode="unknown", jurisdictions=(),
        provenance={"scope_resolution": {"value": "unknown"}},
    )  # fmt: skip
    return IncomingChunk(**(base | over))  # type: ignore[arg-type]


def test_a_chunk_is_live_only_with_a_vector_a_mode_and_a_decided_scope() -> None:
    from core.models.ingest import initial_state, will_be_live

    assert initial_state(_chunk(), True) == ("live", None)
    assert initial_state(_chunk(), False) == ("quarantined", "enrichment_missing: embedding")
    assert initial_state(_chunk(jurisdiction_mode=None), True)[1] == "enrichment_missing"
    assert initial_state(_chunk(provenance={}), True) == (
        "quarantined", "enrichment_missing: scope_resolution",
    )  # fmt: skip
    assert will_be_live(_chunk()) and not will_be_live(_chunk(authority_type="carrier_to_agency"))


def test_a_scope_that_disagrees_with_the_array_is_quarantined_before_the_database_refuses_it() -> (
    None
):
    from core.models.ingest import initial_state

    expanded_but_empty = _chunk(provenance={"scope_resolution": {"value": "expanded"}})
    unknown_but_filled = _chunk(jurisdictions=("US-TX",), jurisdiction_mode="explicit_inclusion")
    for chunk in (expanded_but_empty, unknown_but_filled):
        assert initial_state(chunk, True) == ("quarantined", "enrichment_failed: scope_mismatch")


def test_a_level_two_chunk_never_needs_a_vector_until_it_is_confirmed() -> None:
    from core.models.ingest import initial_state

    assert initial_state(_chunk(authority_type="carrier_to_agency"), False) == (
        "quarantined", "awaiting_human_confirmation",
    )  # fmt: skip
