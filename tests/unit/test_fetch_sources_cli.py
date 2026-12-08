"""ops/fetch_sources.py arguments: --carrier is required (no "all"); --has-document narrows a wave
to sources already ingested, so a re-fetch expected to noop runs apart from first fetches."""

from uuid import uuid4

import pytest

from core.db.repositories.crawl import FetchTarget
from ops.fetch_sources import chosen, parse


def target(has_document: bool) -> FetchTarget:
    return FetchTarget(uuid4(), "https://carrier.example/g.pdf", "pdf", 0, has_document)


def test_a_carrier_is_required() -> None:
    with pytest.raises(SystemExit):
        parse([])


def test_has_document_takes_only_sources_already_ingested() -> None:
    old, new = target(True), target(False)
    assert chosen([old, new], has_document=True) == [old]
    assert chosen([old, new], has_document=False) == [old, new]
    assert parse(["--carrier", "carrier-A", "--has-document"]).has_document is True
    assert parse(["--carrier", "carrier-A"]).has_document is False
