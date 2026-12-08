"""The re-baseline CLI never has an "all sources" default (ADR 0040): an operator names what to re-read."""

from uuid import uuid4

import pytest

from ops.rebaseline import parse

pytestmark = pytest.mark.unit


def test_a_rebaseline_with_no_sources_named_is_refused() -> None:
    with pytest.raises(SystemExit):
        parse([])


def test_source_ids_and_a_carrier_together_are_refused() -> None:
    with pytest.raises(SystemExit):
        parse([str(uuid4()), "--carrier", "carrier-A"])


def test_a_carrier_or_source_ids_alone_are_accepted() -> None:
    assert parse(["--carrier", "carrier-A"]).carrier == "carrier-A"
    sid = uuid4()
    assert parse([str(sid)]).sources == [sid]
