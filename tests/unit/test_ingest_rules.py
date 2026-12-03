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
