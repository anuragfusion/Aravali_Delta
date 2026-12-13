"""ADR 0056 ruling R4: a document read by the structure reader carries the reader version in its parser
version, so a new model or prompt is an explicit re-baseline, never a silent change (invariant 3)."""

from dataclasses import replace

import pytest

from core.chunking.version import versions_for
from core.models.blocks import ParsedDocument

pytestmark = pytest.mark.unit
DOC = ParsedDocument((), "liteparse", "2.21.5")


def test_without_the_reader_the_parser_version_is_unchanged() -> None:
    assert versions_for(DOC).parser.startswith("liteparse/2.21.5+c")
    assert "+r" not in versions_for(DOC).parser.split("+c")[1]


def test_the_reader_version_is_part_of_the_parser_version() -> None:
    a, b = versions_for(replace(DOC, reader="r111")), versions_for(replace(DOC, reader="r222"))
    assert a.parser.endswith("+r111") and a.parser != b.parser != versions_for(DOC).parser
