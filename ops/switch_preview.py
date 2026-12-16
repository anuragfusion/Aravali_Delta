"""Before a switched source's re-baseline: what the reader would write against the pattern rows live today
(ADR 0057). READ ONLY: no model call (a missing stored half is a skip, never a read), no write, no job.

    uv run python -m ops.switch_preview SOURCE_ID [SOURCE_ID ...] [--show N]

Per document: rows on each side, rows by line, classes only one side has, a different level on the same
class and line, and the gate: PASS only with no class lost, at least as many rows and no level
difference (the owner's per-document gate). Classes are matched by printed wording with case, spacing
and punctuation ignored; a class the reader words differently shows as one lost and one found, listed
for a person to judge, never matched by a guess. --show N prints up to N class names per difference
(class names only, no chunk text). Exit 1 if any document fails or is skipped.
"""

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from core.chunking.vision import norm
from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.appetite import fetch_live_source_rows
from core.db.repositories.legend import fetch_confirmed_lob_codes, fetch_legend_entries
from core.enrichment.confirmed_levels import level_table
from core.enrichment.read_document import kinds_for
from core.enrichment.reader_ingest import ReaderGiven, gate_open, llm_read_silent
from core.models.context import GLOBAL
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store
from ops.backfill_reader_entries import NoModel, load_reading, missing_pages

Row = tuple[str, str, str]  # (class label, lob_code, level)
Key = tuple[str, str]  # (class label as printed, lob_code)


@dataclass(frozen=True)
class Preview:
    pattern_rows: int
    reader_rows: int
    by_lob: dict[str, tuple[int, int]]
    pattern_only: list[Key]
    reader_only: list[Key]
    level_differs: list[tuple[str, str, tuple[str, ...], tuple[str, ...]]]
    reasons: list[str] = field(default_factory=list)
    cut_short: list[tuple[str, str, str]] = field(default_factory=list)  # (pattern, reader, lob)

    @property
    def halts(self) -> bool:
        return self.pattern_rows > 0 and self.reader_rows == 0  # rows_vanished (ADR 0057)

    @property
    def passes(self) -> bool:
        return not self.reasons

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)


def _levels(rows: Sequence[Row]) -> dict[tuple[str, str], set[str]]:
    out: dict[tuple[str, str], set[str]] = defaultdict(set)
    for cls, lob, level in rows:
        out[(norm(cls), lob)].add(level)
    return out


def _cut_short(p: Iterable[Key], rd: Iterable[Key]) -> dict[Key, Key]:
    """Pattern key -> the ONE reader key on the same line whose name continues it at a word
    boundary (the pattern path cut long names at a line end). Two candidates: no match."""
    p_only, r_only = set(p) - set(rd), set(rd) - set(p)
    out: dict[Key, Key] = {}
    for pk in p_only:
        hits = [rk for rk in r_only if rk[1] == pk[1] and rk[0].startswith(pk[0] + " ")]
        if len(hits) == 1:
            out[pk] = hits[0]
    taken = Counter(out.values())
    return {pk: rk for pk, rk in out.items() if taken[rk] == 1}


def compare(pattern: Sequence[Row], reader: Sequence[Row]) -> Preview:
    """Pure. One document's pattern rows against its reader rows."""
    printed = {
        (norm(c), lob): (c, lob) for c, lob, _ in [*reader, *pattern]
    }  # pattern wording wins
    p, rd = _levels(pattern), _levels(reader)
    cut = _cut_short(p, rd)
    for pk, rk in cut.items():
        p[rk] = p.pop(pk)
    lobs = Counter(lob for _, lob, _ in pattern), Counter(lob for _, lob, _ in reader)
    differs = [
        (*printed[k], tuple(sorted(p[k])), tuple(sorted(rd[k])))
        for k in sorted(p.keys() & rd.keys())
        if p[k] != rd[k]
    ]
    pv = Preview(
        len(pattern), len(reader),
        {lob: (lobs[0][lob], lobs[1][lob]) for lob in sorted(lobs[0] | lobs[1])},
        [printed[k] for k in sorted(p.keys() - rd.keys())],
        [printed[k] for k in sorted(rd.keys() - p.keys())],
        differs,
        cut_short=[(printed[pk][0], printed[rk][0], pk[1]) for pk, rk in sorted(cut.items())],
    )  # fmt: skip
    return replace(pv, reasons=_reasons(pv))


def _reasons(pv: Preview) -> list[str]:
    out = []
    if pv.halts:
        out.append("no reader row: the re-baseline would halt (rows_vanished)")
    if pv.pattern_only:
        out.append(f"{len(pv.pattern_only)} class/line pairs lost")
    if pv.reader_rows < pv.pattern_rows:
        out.append(f"fewer rows ({pv.reader_rows} < {pv.pattern_rows})")
    if pv.level_differs:
        out.append(f"{len(pv.level_differs)} level differences")
    return out


async def reader_rows(
    engine: AsyncEngine,
    store: ObjectStore,
    settings: Settings,
    source_id: UUID,
    blind: bool = False,
) -> list[Row] | str:
    """The rows a re-baseline would draft now, from stored replies and confirmed entries. `blind`:
    as if the source were switched, without switching it (ADR 0058 T6)."""
    got = await load_reading(engine, store, settings, source_id, blind)
    if isinstance(got, str):
        return got
    if not gate_open(GLOBAL, settings.reader_ingest_enabled, got.chunks):
        return "gate closed: not switched, or the pattern path still drafts rows"
    missing = missing_pages(got.doc, got.stored, kinds_for(got.cfg))
    if missing:
        return f"missing stored replies on pages {missing}"
    async with plain_session(engine) as s:
        codes = await fetch_confirmed_lob_codes(s, got.document_id)
        table = level_table(
            await fetch_legend_entries(s, got.document_id), settings.confirmed_level_confidence
        )
    given = ReaderGiven(dict(got.stored), codes, got.render)
    res = await llm_read_silent(
        NoModel(), got.doc, got.chunks, replace(got.cfg, table=table), given
    )
    return [(d.class_label, d.lob_code, d.appetite) for c in [*res.chunks, *res.sections]
            for d in c.appetite]  # fmt: skip


async def preview_source(
    engine: AsyncEngine,
    store: ObjectStore,
    settings: Settings,
    source_id: UUID,
    blind: bool = False,
) -> Preview | str:
    reader = await reader_rows(engine, store, settings, source_id, blind)
    if isinstance(reader, str):
        return reader
    async with plain_session(engine) as s:
        live = await fetch_live_source_rows(s, source_id)
    return compare([(r["class_label"], r["lob_code"], r["appetite"]) for r in live], reader)


def report(source_id: UUID, pv: Preview | str, show: int) -> list[str]:
    if isinstance(pv, str):
        return [f"{source_id} SKIPPED: {pv}"]
    out = [f"{source_id} {'PASS' if pv.passes else 'FAIL: ' + pv.reason}",
           f"  rows: pattern {pv.pattern_rows}, reader {pv.reader_rows}",
           "  by line (pattern/reader): "
           + ", ".join(f"{lob} {a}/{b}" for lob, (a, b) in pv.by_lob.items()),
           f"  class/line pairs: pattern only {len(pv.pattern_only)}, "
           f"reader only {len(pv.reader_only)}, level differs {len(pv.level_differs)}, "
           f"pattern name cut short {len(pv.cut_short)}"]  # fmt: skip
    for name, items in (("pattern only", pv.pattern_only), ("reader only", pv.reader_only),
                        ("level differs", pv.level_differs), ("cut short", pv.cut_short)):  # fmt: skip
        out += [f"    {name}: {item}" for item in items[:show]]
    return out


async def run(args: argparse.Namespace) -> bool:
    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    ok = True
    try:
        for sid in args.sources:
            pv = await preview_source(engine, S3Store(settings), settings, sid, args.blind)
            print("\n".join(report(sid, pv, args.show)))
            ok = ok and isinstance(pv, Preview) and pv.passes
    finally:
        await engine.dispose()
    return ok


def main() -> None:
    p = argparse.ArgumentParser(prog="ops.switch_preview")
    p.add_argument("sources", nargs="+", type=UUID)
    p.add_argument("--show", type=int, default=0, help="class names per difference (default 0)")
    p.add_argument("--blind", action="store_true",
                   help="as if the source were switched, without switching it (ADR 0058 T6)")  # fmt: skip
    sys.exit(0 if asyncio.run(run(p.parse_args())) else 1)


if __name__ == "__main__":
    main()
