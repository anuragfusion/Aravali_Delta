"""Layout parameters that change chunk output for the same bytes (ADR 0051). Never read from the
environment. `tests/unit/test_layout_params.py` pins their hash to `CHUNKER_VERSION`: changing a value
fails that test until the chunker version is bumped and the new hash pinned, which also brings the
golden diff and the re-baseline. Constants older than this module move here when their rule changes.
"""

import hashlib
import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class LayoutParams:
    column_gap_heights: float = 1.5  # a column gutter is wider than this many line heights (F4)
    # A column region has at least this many lines with text on both sides.
    column_min_lines: int = 3
    column_min_chars: int = 20  # median characters per side: both columns must read as paragraphs
    # A left and a right line within this many line heights vertically sit side by side, though
    # their baselines differ (F4b).
    column_pair_heights: float = 1.5
    # Text reported as turned by less than this many degrees can still be slanted type on a level line
    # (F6); at this angle or more it runs as much down the page as across, and stays out of prose.
    slant_max_degrees: float = 45.0
    # A run truly turned by an angle under 45 degrees has a box taller than its width times
    # tan(angle). One at most this share of that height is italic type on a level line (F6).
    slant_box_share: float = 0.5
    # A headed segment column (ADR 0059): a name's next line closer than this many word heights is the
    # same name, wrapped; and the names must group rows, covering at least this many rows each on average.
    segment_wrap_heights: float = 1.6
    segment_rows_per_name: float = 2.0
    # A mark of a colour two legend swatches share (a ring and a dot, ADR 0061): the middle third of its
    # coloured extent is at most this share coloured for a ring, at least this share for a dot; between
    # the two, its fill is not read.
    ring_centre_max: float = 0.2
    dot_centre_min: float = 0.6


PARAMS = LayoutParams()


def params_hash(p: LayoutParams = PARAMS) -> str:
    return hashlib.sha256(json.dumps(asdict(p), sort_keys=True).encode()).hexdigest()[:12]
