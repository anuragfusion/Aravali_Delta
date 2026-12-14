"""The written appetite rows of a database, as a rows file for the verdict test (ops/verdict_eval.py).

One line per (guide, page, class, line, printed wording), the states it was written for collapsed. The
rule path keeps a row's line as a code, not as printed, so `line` is empty and the test matches the
fact's printed line through the code table (core/enrichment/wording.LOBS). A row keeps its group or
segment only in its evidence text, so `group` holds that text. Read-only; point it at a
copy with PG_DB=<name>.

    uv run python -m ops.verdict_rows --out rows.jsonl
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.appetite import fetch_rows_for_verdicts
from ops.reading_report import targets
from ops.verdict_truth import file_name


def as_row(r: Mapping[str, Any], file: str) -> dict[str, Any]:
    return {"file": file, "page": int(r["page_start"]), "class_label": r["class_label"],
            "printed_label": r["printed_label"], "line": None, "lob_code": r["lob_code"],
            "wording": r["raw_label"], "level": r["appetite"], "group": r["evidence"]}  # fmt: skip


async def run(args: argparse.Namespace) -> int:
    eng = create_engine(get_settings(), DbRole.SERVICE)
    async with plain_session(eng) as s:
        rows = await fetch_rows_for_verdicts(s)
    carriers = json.loads(args.splits.read_text())["splits"]
    found, _ = await targets(eng, sorted({c for cs in carriers.values() for c in cs}), "")
    await eng.dispose()
    names = {t.source.source_id: file_name(t) for t in found}
    out = [as_row(r, names[r["source_id"]]) for r in rows if r["source_id"] in names]
    args.out.write_text("".join(json.dumps(r) + "\n" for r in out))
    print(f"{len(out)} rows from {len({r['file'] for r in out})} guides -> {args.out}")
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Export written appetite rows for the verdict test.")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--splits", type=Path, default=Path(__file__).with_name("eval_splits.json"))
    return p.parse_args(argv)


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
