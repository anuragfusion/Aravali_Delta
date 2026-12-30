"""The answer-accuracy test, retrieval stage (docs/14-evaluation.md: Recall@5, measured per stage).
Each question in `ops/eval_questions.jsonl` was written from one known fact (`ops/reading_facts.jsonl`)
and carries that fact's quote. The test asks the real hybrid search (`core.retrieval.search.retrieve`)
and records the rank of the first hit holding the quote whole (`intact`, the fact check's own rule) and
of the first holding every word of it in any order.

    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.retrieval_eval --out DIR [--state US-TX] [--k 10]

Three modes per question. `carrier` sends the carrier filter only: what the text and the ranking can
do. `state` adds one state, as /v1/retrieve always sends a state set: a chunk of unknown jurisdiction
never matches a state (core/retrieval/filters.py). `state+unstated` reads the state's matches and then
ADR 0059's separate list of text from guides naming no states, as /v1/retrieve returns it with
`include_unconfirmed` (`two_lists`). Its numbers are new on the merged line: the shubham line measured
`unstated_chunks` (ADR 0072, not merged), and the two are not compared. Read-only: spend records are
dropped. Point it at a copy of the database with PG_DB=<name>. The held-back half of the
questions (docs/14: never tuned against) is reported as totals; its rows go to their own file.
"""

import argparse
import asyncio
import json
import re
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx

from core.config.settings import DbRole, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.documents import fetch_global_source_carriers
from core.db.repositories.reference import fetch_carrier_name
from core.llm.client import LlmGateway
from core.models.context import TenantContext
from core.models.search import Filters, Hit, SearchRequest
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from core.retrieval.unconfirmed import fetch_places, mark
from ops.fact_check import status

QUESTIONS = Path(__file__).with_name("eval_questions.jsonl")
MODES = ("carrier", "state", "state+unstated")  # the default run
# `open`: no carrier and no state, what a person gets with empty filter boxes (opt-in with --modes)
ALL_MODES = (*MODES, "open")
TENANT = "agy_eval"


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    carrier: str
    file: str
    page: int
    area: str
    visual: bool  # the fact was read from a mark or an image: no text can hold it
    split: str  # "dev" (inspected) or "holdout" (totals only)
    question: str
    quote: str


@dataclass(frozen=True)
class Outcome:
    id: str
    mode: str
    split: str
    carrier: str
    visual: bool
    rank_intact: int | None  # 1-based rank of the first hit holding the quote whole
    rank_garbled: int | None  # ... holding every word of it, in any order
    hits: int


def load_questions(path: Path = QUESTIONS) -> list[EvalQuestion]:
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return [EvalQuestion(**r) for r in rows]


_ITEMS = re.compile(r" / | \| |; ")


def evidence(quote: str, text: str) -> str | None:
    """'intact', 'garbled' or None for one hit, by ops/fact_check.py's rule. A quote that lists items
    from different columns ("A / B / C"), a table row quoted cell by cell ("A | B | C"), or rows joined
    by "; " was never one string on the page (a table is stored in its own reading order): it is intact
    when every item is whole in the hit, in any order."""
    found = status(quote, [text])
    if found == "garbled":
        parts = [p for p in _ITEMS.split(quote) if p.strip()]
        if len(parts) > 1 and all(status(p, [text]) == "intact" for p in parts):
            return "intact"
    return found if found in ("intact", "garbled") else None


def first_ranks(quote: str, texts: Sequence[str]) -> tuple[int | None, int | None]:
    intact = garbled = None
    for rank, text in enumerate(texts, start=1):
        found = evidence(quote, text)
        if found == "intact" and intact is None:
            intact = rank
        if found is not None and garbled is None:
            garbled = rank
    return intact, garbled


def _recall(ranks: Sequence[int | None], at: int) -> float:
    return (
        round(sum(1 for r in ranks if r is not None and r <= at) / len(ranks), 4) if ranks else 0.0
    )


def summarise(outcomes: Sequence[Outcome], k: int) -> dict[str, dict[str, float]]:
    """Per split and mode, over text facts only; questions about a mark are counted apart."""
    groups: dict[str, list[Outcome]] = defaultdict(list)
    for o in outcomes:
        groups[f"{o.split}/{o.mode}"].append(o)
    out: dict[str, dict[str, float]] = {}
    for key, group in sorted(groups.items()):
        text = [o for o in group if not o.visual]
        whole = [o.rank_intact for o in text]
        scattered = [o.rank_garbled for o in text]
        mrr = sum(1 / r for r in whole if r is not None and r <= k) / len(text) if text else 0.0
        out[key] = {"n": len(text), "visual_n": len(group) - len(text),
                    "recall@1": _recall(whole, 1), "recall@5": _recall(whole, 5),
                    f"recall@{k}": _recall(whole, k), "recall@5_any_order": _recall(scattered, 5),
                    f"recall@{k}_any_order": _recall(scattered, k), f"mrr@{k}": round(mrr, 4),
                    "no_hits": sum(1 for o in text if o.hits == 0)}  # fmt: skip
    return out


async def carrier_ids(engine: AsyncEngine) -> dict[str, UUID]:
    async with plain_session(engine) as s:
        ids = sorted(set((await fetch_global_source_carriers(s)).values()), key=str)
        return {name: i for i in ids if (name := await fetch_carrier_name(s, i))}


def mode_filters(
    mode: str, state: str, carrier: UUID
) -> tuple[tuple[str, ...], tuple[UUID, ...], bool]:
    """(states, carriers, with the list of guides naming no states) a mode sends."""
    states = (state,) if mode.startswith("state") else ()
    carriers = () if mode == "open" else (carrier,)
    return states, carriers, mode == "state+unstated"  # ADR 0059: matches, then guides naming none


async def two_lists(
    deps: RetrievalDeps, req: SearchRequest, unconfirmed: bool = True
) -> tuple[tuple[Hit, ...], tuple[Hit, ...]]:
    """(the states' matches, ADR 0059's list of text from guides naming no states), as /v1/retrieve
    returns them with `include_unconfirmed` (core/retrieve_all.retrieve_resolved): the list is searched
    only for asked states within reach, read again by `mark`, and cut to k."""
    ctx = TenantContext(TENANT)
    states = req.filters.jurisdictions
    places = await fetch_places(deps.engine, ctx, states) if unconfirmed and states else None
    blind = None
    if places and places.by_country:
        blind = Filters((), req.filters.carrier_ids, blind_countries=tuple(places.by_country))
    res = await retrieve(deps, ctx, replace(req, unconfirmed=blind), str(uuid4()))
    marked = await mark(deps.engine, ctx, res.unconfirmed, places, req.k) if places else ()
    return res.hits, tuple(u.hit for u in marked)


async def ask(deps: RetrievalDeps, q: EvalQuestion, mode: str, carrier: UUID, args: Any) -> Outcome:
    states, carriers, apart = mode_filters(mode, args.state, carrier)
    req = SearchRequest(q.question, build_filters(states, carriers), args.k)
    hits, extra = await two_lists(deps, req, apart)
    texts = [f"{h.display_path} {h.text}" for h in (*hits, *extra)]
    intact, garbled = first_ranks(q.quote, texts)
    return Outcome(q.id, mode, q.split, q.carrier, q.visual, intact, garbled, len(hits))


def _print(summary: dict[str, dict[str, float]], k: int, db: str) -> None:
    print(f"database {db}; Recall@k = share of questions with the quote whole in the top k hits")
    head = ("n", "recall@1", "recall@5", f"recall@{k}", "recall@5_any_order", f"mrr@{k}", "no_hits")
    print(f"{'split/mode':18}" + "".join(f"{h:>20}" for h in head))
    for key, m in summary.items():
        print(f"{key:18}" + "".join(f"{m[h]:>20}" for h in head))


def _write(out: Path, outcomes: Sequence[Outcome], summary: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for split in sorted({"dev", "holdout"} | {o.split for o in outcomes}):  # validation, sealed too
        rows = [asdict(o) for o in outcomes if o.split == split]
        (out / f"{split}_outcomes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    service = create_engine(settings, DbRole.SERVICE)  # sources are operations data
    ids = await carrier_ids(service)
    await service.dispose()
    questions = load_questions(args.questions)
    unknown = sorted({q.carrier for q in questions} - ids.keys())
    if unknown:  # a skipped carrier would quietly shrink the test
        print(
            f"carriers not in the database (use the registry's names): {unknown}", file=sys.stderr
        )
        return 2
    engine = create_engine(settings, DbRole.API)  # the search runs as the API does

    async def sink(_record: object) -> None:  # spend records dropped: the test writes nothing
        return None

    outcomes: list[Outcome] = []
    async with httpx.AsyncClient(timeout=120) as http:
        deps = RetrievalDeps(engine, LlmGateway(settings, http, sink), settings)
        for q in questions:
            for mode in args.modes:
                outcomes.append(await ask(deps, q, mode, ids[q.carrier], args))
    await engine.dispose()
    summary = {"database": settings.pg_db, "state": args.state, "k": args.k,
               "questions": len(questions), "metrics": summarise(outcomes, args.k)}  # fmt: skip
    _write(args.out, outcomes, summary)
    _print(summary["metrics"], args.k, settings.pg_db)
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Recall@k of the real search on questions with known answers."
    )
    p.add_argument("--out", type=Path, required=True, help="directory for the outcomes and summary")
    p.add_argument("--questions", type=Path, default=QUESTIONS)
    p.add_argument("--state", default="US-TX", help="the state sent in `state` mode")
    p.add_argument("--k", type=int, default=10, help="hits asked for per question")
    p.add_argument(
        "--modes", default=",".join(MODES), help=f"comma-separated, from {', '.join(ALL_MODES)}"
    )
    a = p.parse_args(argv)
    a.modes = [m.strip() for m in a.modes.split(",") if m.strip()]
    if unknown := set(a.modes) - set(ALL_MODES):
        p.error(f"unknown modes: {sorted(unknown)}")
    return a


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
