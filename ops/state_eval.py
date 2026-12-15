"""The multi-state test (retrieval stage). Each question of `ops/eval_questions.jsonl` is asked with
several states, against what its guide itself declares (`ops/eval_doc_states.jsonl`: a title, an "all
50 states" or territory line, read by a person from the rendered pages, not by the tagger) and, where its
quote names states, those (`ops/eval_question_states.jsonl`).

    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.state_eval --out DIR [--per-question 3] [--seed 1]

A search expects one of three things. `match`: the guide (or the quote) names the state, so the answer
should come back as a match. `unstated`: the guide names no states, so the answer belongs with the
chunks of guides naming none (ADR 0052), never a match. `absent`: the guide excludes the state or names
others, so the answer must not come back as a match. Every returned match is also judged against its
own guide: a chunk whose guide does not cover the asked state, and whose text does not name it, leaked
(invisible to the TX-only test). Read-only; spend records are dropped. Point it at a copy with PG_DB.
"""

import argparse
import asyncio
import json
import random
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import httpx

from core.config.settings import DbRole, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.reference import fetch_reference
from core.llm.client import LlmGateway
from core.models.context import TenantContext
from core.models.reference import Reference
from core.models.search import ORDERS, Order, SearchRequest
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from ops.retrieval_eval import (
    QUESTIONS,
    TENANT,
    EvalQuestion,
    carrier_ids,
    first_ranks,
    load_questions,
)

HERE = Path(__file__).parent
DOC_STATES, QUESTION_STATES = HERE / "eval_doc_states.jsonl", HERE / "eval_question_states.jsonl"
LEAKS = frozenset({"leak_excluded", "leak_outside", "leak_unstated"})
# Two-letter codes that are also words or common abbreviations ("IN APPETITE", "NC" = non-combustible):
# they name a state only inside a list of codes.
AMBIGUOUS = frozenset("AL CO DE GA HI ID IN LA MA MD ME MO MS MT NC NE OK OR PA SC".split())
_CODE_LIST = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]{2}(?:\s*(?:,|/|&|\band\b)\s*[A-Z]{2})+(?![A-Za-z0-9])"
)


@dataclass(frozen=True)
class DocScope:
    source_id: str
    file: str
    include: frozenset[str]  # the states the guide says it covers; empty: it names none
    exclude: frozenset[str]  # the states it says it does not
    judgment: bool  # a reasonable reader could read the declaration otherwise


@dataclass(frozen=True)
class Truth:
    docs: Mapping[str, DocScope]  # by source id
    question_states: Mapping[str, frozenset[str]]  # by question id: the states its quote is about
    universe: tuple[str, ...]  # the states a search may ask: US states and DC
    names: Mapping[str, str]  # lower-case jurisdiction name -> code

    def doc_for(self, file: str) -> DocScope:
        found = [d for d in self.docs.values() if file_key(d.file) == file_key(file)]
        if len(found) != 1:
            raise KeyError(f"no single ground-truth row for {file}")
        return found[0]


@dataclass(frozen=True)
class Search:
    question_id: str
    state: str
    expect: str  # match | unstated | absent


@dataclass(frozen=True)
class StateOutcome:
    question_id: str
    split: str
    state: str
    expect: str
    judgment: bool
    rank_match: int | None  # 1-based rank of the quote, whole, among the matches
    rank_unstated: int | None  # ... among the chunks of guides naming no states
    verdicts: tuple[str, ...]  # each returned match judged against its own guide, in rank order


def file_key(name: str) -> str:
    """The questions spell "%20" as "_20"; the registry keeps the URL's own spelling."""
    return name.replace("%", "_").lower()


def doc_scope(row: Mapping[str, Any], universes: Mapping[str, tuple[str, ...]]) -> DocScope:
    def expand(codes: Sequence[str]) -> frozenset[str]:
        out: set[str] = set()
        for c in codes:
            out |= set(universes[c[:2]]) if c.endswith("-*") else {c}
        return frozenset(out)

    return DocScope(row["source_id"], row["file"], expand(row["include"]), expand(row["exclude"]),
                    bool(row["judgment"]))  # fmt: skip


def load_truth(ref: Reference, docs: Path = DOC_STATES, questions: Path = QUESTION_STATES) -> Truth:
    universes = {"US": tuple(sorted(ref.universe("US"))), "CA": tuple(sorted(ref.universe("CA")))}
    rows = [json.loads(line) for line in docs.read_text().splitlines() if line.strip()]
    own = [json.loads(line) for line in questions.read_text().splitlines() if line.strip()]
    return Truth(
        {r["source_id"]: doc_scope(r, universes) for r in rows},
        {r["id"]: frozenset(r["states"]) for r in own},
        universes["US"],
        {j.name.lower(): j.code for j in ref.jurisdictions},
    )


def _sample(rng: random.Random, pool: set[str] | frozenset[str], n: int) -> list[str]:
    return sorted(rng.sample(sorted(pool), min(n, len(pool))))


def _plan_one(q: EvalQuestion, truth: Truth, rng: random.Random, per: int) -> list[Search]:
    doc = truth.doc_for(q.file)  # refused here when a question's guide has no row
    own = truth.question_states.get(q.id)
    if own:
        return [Search(q.id, s, "match") for s in _sample(rng, own, per)]
    states = set(truth.universe)
    if doc.include:
        inside = (doc.include & states) - doc.exclude
        return [Search(q.id, s, "match") for s in _sample(rng, inside, per)] + [
            Search(q.id, s, "absent") for s in _sample(rng, states - inside, per)
        ]
    return [Search(q.id, s, "unstated") for s in _sample(rng, states - doc.exclude, per + 1)] + [
        Search(q.id, s, "absent") for s in _sample(rng, doc.exclude & states, per)
    ]


def plan_searches(
    questions: Sequence[EvalQuestion], truth: Truth, seed: int, per: int
) -> list[Search]:
    """Each question draws its states from its own generator: adding a question moves no other."""
    out: list[Search] = []
    for q in questions:
        out.extend(_plan_one(q, truth, random.Random(f"{seed}:{q.id}"), per))
    return out


def _named(text: str, names: Mapping[str, str]) -> set[str]:
    low, found = text.lower(), set()
    for name in sorted(names, key=len, reverse=True):  # "west virginia" before "virginia"
        pattern = rf"\b{re.escape(name)}\b"
        if re.search(pattern, low):
            found.add(names[name])
            low = re.sub(pattern, " ", low)
    return found


def names_state(text: str, state: str, names: Mapping[str, str]) -> bool:
    if state in _named(text, names):
        return True
    code = state.split("-", 1)[1]
    if any(code in re.findall(r"[A-Z]{2}", m.group()) for m in _CODE_LIST.finditer(text)):
        return True
    return code not in AMBIGUOUS and bool(
        re.search(rf"(?<![A-Za-z0-9]){code}(?![A-Za-z0-9])", text)
    )


def judge_hit(source_id: str, text: str, state: str, truth: Truth) -> str:
    """ok | names_state | leak_excluded | leak_outside | leak_unstated | unknown_doc. A chunk naming the
    state is not counted as a leak: a passage may be about it, whatever its guide declares."""
    doc = truth.docs.get(source_id)
    if doc is None:
        return "unknown_doc"
    if state in doc.include and state not in doc.exclude:
        return "ok"
    if names_state(text, state, truth.names):
        return "names_state"
    if state in doc.exclude:
        return "leak_excluded"
    return "leak_outside" if doc.include else "leak_unstated"


def _share(n: int, of: int) -> float:
    return round(n / of, 4) if of else 0.0


def _within(rank: int | None, at: int) -> bool:
    return rank is not None and rank <= at


def _metrics(rows: Sequence[StateOutcome], at: int) -> dict[str, float]:
    by = {e: [o for o in rows if o.expect == e] for e in ("match", "unstated", "absent")}
    top = [v for o in rows for v in o.verdicts[:at]]
    m, u, a = by["match"], by["unstated"], by["absent"]
    return {
        "match_n": len(m), "match_recall": _share(sum(_within(o.rank_match, at) for o in m), len(m)),
        "match_only_unstated": _share(sum(not _within(o.rank_match, at) and _within(o.rank_unstated, at)
                                          for o in m), len(m)),
        "unstated_n": len(u), "unstated_recall": _share(sum(_within(o.rank_unstated, at) for o in u), len(u)),
        "unstated_given_state": _share(sum(_within(o.rank_match, at) for o in u), len(u)),
        "absent_n": len(a), "absent_answer_returned": _share(sum(_within(o.rank_match, at) for o in a), len(a)),
        "searches": len(rows),
        "searches_with_leak": _share(sum(any(v in LEAKS for v in o.verdicts[:at]) for o in rows), len(rows)),
        "hits": len(top), "hits_leaked": _share(sum(v in LEAKS for v in top), len(top)),
        "hits_names_state": _share(top.count("names_state"), len(top)),
    }  # fmt: skip


def summarise(outcomes: Sequence[StateOutcome], at: int = 5) -> dict[str, dict[str, float]]:
    """Per split, and per split without the judgment calls (`/firm`)."""
    groups: dict[str, list[StateOutcome]] = defaultdict(list)
    for o in outcomes:
        groups[o.split].append(o)
        if not o.judgment:
            groups[f"{o.split}/firm"].append(o)
    return {key: _metrics(rows, at) for key, rows in sorted(groups.items())}


class MemoEmbed:
    """The gateway with the query embedding kept: a question is embedded once, whatever its state."""

    def __init__(self, gateway: LlmGateway) -> None:
        self._gateway, self._memo = gateway, cast(dict[tuple[str, ...], Any], {})

    async def llm_embed(self, texts: Sequence[str], scope: Any) -> Any:
        key = tuple(texts)
        if key not in self._memo:
            self._memo[key] = await self._gateway.llm_embed(list(texts), scope)
        return self._memo[key]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gateway, name)


@dataclass(frozen=True)
class Run:
    deps: RetrievalDeps
    truth: Truth
    k: int
    order: Order = "state"  # ADR 0063


ABOUT_STATE = ("stated", "excluded")  # a match is read from the label (ADR 0055), in either order


async def ask(run: Run, q: EvalQuestion, search: Search, carrier: UUID) -> StateOutcome:
    filters = build_filters((search.state,), (carrier,))
    req = SearchRequest(q.question, filters, run.k, with_unstated=True, order=run.order)
    res = await retrieve(run.deps, TenantContext(TENANT), req, str(uuid4()))
    pairs = [(h, f"{h.display_path} {h.text}") for h in (*res.hits, *res.unstated)]
    shown = [(h, t) for h, t in pairs if h.jurisdiction_match in ABOUT_STATE]
    match, _ = first_ranks(q.quote, [t for _, t in shown])
    apart, _ = first_ranks(
        q.quote, [t for h, t in pairs if h.jurisdiction_match not in ABOUT_STATE]
    )
    verdicts = tuple(judge_hit(str(h.source_id), t, search.state, run.truth) for h, t in shown)
    judgment = run.truth.doc_for(q.file).judgment and q.id not in run.truth.question_states
    return StateOutcome(
        q.id, q.split, search.state, search.expect, judgment, match, apart, verdicts
    )


def _print(summary: Mapping[str, Mapping[str, float]], at: int) -> None:
    head = ("match_n", "match_recall", "match_only_unstated", "unstated_n", "unstated_recall",
            "unstated_given_state", "absent_n", "absent_answer_returned", "searches_with_leak", "hits_leaked")  # fmt: skip
    print(f"top {at}; recall = share of searches with the quote whole in that list")
    for key, m in summary.items():
        print(f"{key:12}" + "  ".join(f"{h}={m[h]}" for h in head))


async def _reference(engine: AsyncEngine) -> Reference:
    async with plain_session(engine) as s:
        return await fetch_reference(s)


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    service = create_engine(settings, DbRole.SERVICE)
    ids, ref = await carrier_ids(service), await _reference(service)
    await service.dispose()
    questions = load_questions(args.questions)
    truth = load_truth(ref, args.doc_states, args.question_states)
    searches = plan_searches(questions, truth, args.seed, args.per_question)
    by_id = {q.id: q for q in questions}
    engine = create_engine(settings, DbRole.API)

    async def sink(_record: object) -> None:  # spend records dropped: the test writes nothing
        return None

    outcomes: list[StateOutcome] = []
    async with httpx.AsyncClient(timeout=120) as http:
        gateway = cast(LlmGateway, MemoEmbed(LlmGateway(settings, http, sink)))
        state_run = Run(RetrievalDeps(engine, gateway, settings), truth, args.k, args.order)
        for i, s in enumerate(searches, start=1):
            q = by_id[s.question_id]
            outcomes.append(await ask(state_run, q, s, ids[q.carrier]))
            if i % 200 == 0:
                print(f"{i}/{len(searches)} searches", flush=True)
    await engine.dispose()
    summary = summarise(outcomes, args.at)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "outcomes.jsonl").write_text(
        "".join(json.dumps(asdict(o)) + "\n" for o in outcomes)
    )
    (args.out / "summary.json").write_text(json.dumps({"database": settings.pg_db, "seed": args.seed,
        "per_question": args.per_question, "k": args.k, "order": args.order, "at": args.at, "metrics": summary}, indent=2))  # fmt: skip
    _print(summary, args.at)
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Recall and leakage of the real search across states.")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--per-question", type=int, default=3, help="states inside (and outside) per question"
    )
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--k", type=int, default=10, help="hits asked for per search")
    p.add_argument("--order", choices=ORDERS, default="state", help="ADR 0063")
    p.add_argument("--at", type=int, default=5, help="the top ranks the summary reads")
    p.add_argument("--questions", type=Path, default=QUESTIONS)
    p.add_argument("--doc-states", type=Path, default=DOC_STATES)
    p.add_argument("--question-states", type=Path, default=QUESTION_STATES)
    return p.parse_args(argv)


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
