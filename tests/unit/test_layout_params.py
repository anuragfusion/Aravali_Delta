"""ADR 0051: the layout parameters are pinned to the chunker version. A changed value changes chunk
output for the same bytes, so it must come with a CHUNKER_VERSION bump, a golden diff and a re-baseline.
When this test fails: bump CHUNKER_VERSION and add the new pair below; never edit an old pair."""

import pytest

from core.chunking.version import CHUNKER_VERSION
from core.parsing.params import LayoutParams, params_hash

pytestmark = pytest.mark.unit
PINNED = {
    "c11": "bfdba30c8782",
    "c12": "bfdba30c8782",
    "c13": "bcef8f90566e",
    "c14": "912b941704f7",
    "c15": "e3fbb652b738",
    "c16": "a33dd4a8583d",
    "c17": "a33dd4a8583d",  # ADR 0065 changes legends and marks, no layout parameter
    "c18": "a33dd4a8583d",  # ADR 0065 addendum: a title is not a group heading, no layout parameter
}


def test_the_layout_parameters_are_pinned_to_the_chunker_version() -> None:
    assert PINNED.get(CHUNKER_VERSION) == params_hash(), (
        "a layout parameter changed without a chunker version bump (ADR 0051)"
    )


def test_any_changed_value_changes_the_hash() -> None:
    assert params_hash(LayoutParams(column_min_chars=21)) != params_hash()
    assert params_hash(LayoutParams(column_gap_heights=1.6)) != params_hash()
    assert params_hash(LayoutParams(slant_max_degrees=40.0)) != params_hash()
    assert params_hash(LayoutParams(slant_box_share=0.6)) != params_hash()
    assert params_hash(LayoutParams(column_pair_heights=2.0)) != params_hash()
    assert params_hash(LayoutParams(ring_centre_max=0.3)) != params_hash()
    assert params_hash(LayoutParams(dot_centre_min=0.5)) != params_hash()
