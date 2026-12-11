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


PARAMS = LayoutParams()


def params_hash(p: LayoutParams = PARAMS) -> str:
    return hashlib.sha256(json.dumps(asdict(p), sort_keys=True).encode()).hexdigest()[:12]
