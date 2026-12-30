"""Where a run's replies and outputs live. DYN_TAG picks the run: v1 is the first run (runs/, out/, kept as it
was); any other tag writes runs_<tag>/ and out_<tag>/. Default v15 (owner, 2026-12-31: "yes make v15 the default"; v14
before it, owner 2026-12-30; v13 before that the same day, v11 before that, owner 2026-12-22). The answer records stay in out_v11/: run dyn_eval.py under
DYN_TAG=v11 (see its header)."""

import os
import pathlib

HERE = pathlib.Path(__file__).parent
TAG = os.environ.get("DYN_TAG", "v15")
RUNS = HERE / ("runs" if TAG == "v1" else f"runs_{TAG}")
OUT = HERE / ("out" if TAG == "v1" else f"out_{TAG}")
if os.environ.get("DYN_OUT"):  # a variant's outputs apart from the run's (e.g. out_v11h, 2026-12-29); reads stay in RUNS
    OUT = HERE / os.environ["DYN_OUT"]
GUIDES_FILE = HERE / os.environ.get("DYN_GUIDES", "guides.json")  # another guide list (e.g. guides_text.json, 2026-12-30)
