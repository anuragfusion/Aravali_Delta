"""Build the class-question test (owner, 2026-12-15; plan in ops/class_questions.py). Four steps, each resumable
from its file in --out, under one spend ledger:

  plan     seeds from the confirmed verdict facts; each seed's own row located by the real search (its
           carrier, every state) to choose the question's state; a seed whose row is not found is skipped
  draft    the drafter writes the questions; code refuses one naming no state or naming a carrier
  judge    the 30 printed class names nearest the seed (local embeddings) go to two judges; a name both
           pick is an answer; the seed's own name always is
  approve  each answer checked findable for the question's state (its carrier, that state + guides naming
           none); one question per business per split; held-back questions overlapping development dropped

Prints counts, never a question. Run from Aravali_Delta with the dev database and local embeddings:
  EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.draft_class_questions STEP --out DIR [--budget 3]
"""

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx

from core.config.settings import DbRole, Settings, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.documents import fetch_global_source_carriers
from core.llm.client import LlmGateway
from core.llm.errors import GatewayError, OffSchemaError, OutputTruncatedError
from core.models.context import CallScope, TenantContext
from core.models.search import Hit, Order, SearchRequest
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from ops import class_pool as cp
from ops import class_questions as cq
from ops.retrieval_eval import TENANT, carrier_ids, evidence
from ops.structure_trial import Ledger, _settings
from seeds.jurisdictions import US_STATES

SPLITS = ("development", "validation", "sealed")
PLAN_CAP = {"development": 200, "validation": 90, "sealed": 60}  # seeds located before drafting
FINAL_CAP = {"development": 150, "validation": 60, "sealed": 25}
ALL_STATES = tuple(f"US-{s}" for s in US_STATES)
BATCH = 10


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return (
        [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
    )


def _append(path: Path, row: dict[str, Any]) -> None:
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


class Search:
    """The real hybrid search as the API runs it, with each hit's carrier by name."""

    def __init__(
        self, deps: RetrievalDeps, carrier_of: dict[UUID, str], ids: dict[str, UUID]
    ) -> None:
        self.deps, self.carrier_of, self.ids = deps, carrier_of, ids
        self.gate = asyncio.Semaphore(4)

    async def lists(
        self, query: str, states: Sequence[str], carrier: str | None, k: int, order: Order = "state"
    ) -> tuple[list[Hit], list[Hit]]:
        """(the states' matches, the chunks of guides naming no states): the two lists people see. With
        order "topic" (ADR 0063), one list of both, ranked by relevance, and an empty second."""
        cars = (self.ids[carrier],) if carrier else ()
        req = SearchRequest(query, build_filters(states, cars), k, with_unstated=True, order=order)
        async with self.gate:
            res = await retrieve(self.deps, TenantContext(TENANT), req, str(uuid4()))
        return list(res.hits), list(res.unstated)

    async def run(
        self, query: str, states: Sequence[str], carrier: str | None, k: int
    ) -> list[Hit]:
        main, apart = await self.lists(query, states, carrier, k)
        return [*main, *apart]

    def carrier(self, h: Hit) -> str | None:
        return self.carrier_of.get(h.source_id)


async def _with_search(settings: Settings, body: Callable[[Search], Awaitable[None]]) -> None:
    service = create_engine(settings, DbRole.SERVICE)
    ids = await carrier_ids(service)
    async with plain_session(service) as s:
        by_source = await fetch_global_source_carriers(s)
    await service.dispose()
    names = {v: k for k, v in ids.items()}
    engine = create_engine(settings, DbRole.API)

    async def sink(_r: object) -> None:
        return None

    async with httpx.AsyncClient(timeout=180) as http:
        deps = RetrievalDeps(engine, LlmGateway(settings, http, sink), settings)
        await body(Search(deps, {s: names[c] for s, c in by_source.items() if c in names}, ids))
    await engine.dispose()


def _ordered(facts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hash order, carriers taken in turn (one carrier's long list cannot fill the set), one per name."""
    by_carrier: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in sorted(facts, key=lambda f: cq.digest(f["id"])):
        by_carrier[f["carrier"]].append(f)
    out, seen = [], set()
    for i in range(max((len(v) for v in by_carrier.values()), default=0)):
        for car in sorted(by_carrier):
            if (
                i < len(by_carrier[car])
                and (n := cq.norm(by_carrier[car][i]["class_label"])) not in seen
            ):
                seen.add(n)
                out.append(by_carrier[car][i])
    return out


async def _locate(search: Search, f: dict[str, Any]) -> cq.Seed | None:
    query = f["class_label"] + (f" {f['group']}" if f.get("group") else "")
    if f["carrier"] not in search.ids:
        return None
    hits = await search.run(query, ALL_STATES, f["carrier"], 30)
    found = [
        h for h in hits if evidence(f["class_label"], f"{h.display_path} {h.text}") == "intact"
    ]
    if not found:
        return None
    national = any(h.jurisdiction_mode in ("unknown", "varies_unspecified") for h in found)
    named = {j for h in found for j in h.jurisdictions} - {
        x for h in found for x in h.jurisdiction_exclusions
    }
    state = cq.state_for(f["id"], sorted(named), national)
    if state is None:
        return None
    return cq.Seed(f["id"], f["split"], f["carrier"], f["file"], f["page"], f["class_label"], f.get("group"),
                   cq.line_for(f.get("line")), f["wording"], state, cq.style_for(f["id"]))  # fmt: skip


async def plan(args: argparse.Namespace) -> int:
    out = args.out / "seeds.jsonl"
    done = {r["fact_id"] for r in _jsonl(out)} | {
        r["fact_id"] for r in _jsonl(args.out / "unlocated.jsonl")
    }

    async def body(search: Search) -> None:
        for split in SPLITS:
            facts = _ordered(_jsonl(Path(f"ops/eval_verdicts_{split}.jsonl")))
            have = sum(1 for r in _jsonl(out) if r["split"] == split)
            todo = [f for f in facts if f["id"] not in done]
            for i in range(0, len(todo), 8):
                if have >= PLAN_CAP[split]:
                    break
                for f, s in zip(
                    todo[i : i + 8],
                    await asyncio.gather(*(_locate(search, f) for f in todo[i : i + 8])),
                    strict=True,
                ):  # noqa: E501
                    if s is None:
                        _append(args.out / "unlocated.jsonl", {"fact_id": f["id"], "split": split})
                    elif have < PLAN_CAP[split]:
                        _append(out, asdict(s))
                        have += 1
            print(f"plan {split}: {have} seeds located", flush=True)

    await _with_search(get_settings(), body)
    print(f"not located: {len(_jsonl(args.out / 'unlocated.jsonl'))}")
    return 0


async def _carrier_names(settings: Settings) -> list[str]:
    service = create_engine(settings, DbRole.SERVICE)
    names = list(await carrier_ids(service))
    await service.dispose()
    return names


def _gateway(alias: str, http: httpx.AsyncClient, ledger: Ledger) -> LlmGateway:
    return LlmGateway(_settings(alias), http, ledger.sink)


async def _draft_batch(gw: LlmGateway, batch: Sequence[cq.Seed]) -> dict[int, str]:
    try:
        reply = await gw.llm_extract(cq.DRAFT_SYSTEM, cq.draft_listing(batch), cq.DraftReply,
                                     CallScope("GLOBAL", str(uuid4())))  # fmt: skip
    except (OffSchemaError, OutputTruncatedError, GatewayError):
        return {}
    return {d.n: d.question.strip() for d in reply.questions if 1 <= d.n <= len(batch)}


async def draft(args: argparse.Namespace) -> int:
    out, ledger = (
        args.out / "drafts.jsonl",
        Ledger(args.out / "costs.jsonl", Decimal(str(args.budget))),
    )
    seeds = [cq.Seed(**r) for r in _jsonl(args.out / "seeds.jsonl")]
    rows = _jsonl(out)
    tries = defaultdict(int, {r["fact_id"]: 0 for r in rows})
    for r in rows:
        tries[r["fact_id"]] += 1
    ok = {r["fact_id"] for r in rows if r["refused"] is None}
    todo = [s for s in seeds if s.fact_id not in ok and tries[s.fact_id] < 2]
    words = cq.carrier_words(await _carrier_names(get_settings()))
    async with httpx.AsyncClient(timeout=300) as http:
        gw = _gateway(cq.DRAFTER, http, ledger)
        for i in range(0, len(todo), BATCH):
            if ledger.over():
                print("budget reached", file=sys.stderr)
                return 1
            batch = todo[i : i + BATCH]
            got = await _draft_batch(gw, batch)
            for n, s in enumerate(batch, 1):
                text = got.get(n)
                why = "no question" if text is None else cq.refusal(text, s, words)
                _append(out, {"fact_id": s.fact_id, "question": text, "refused": why})
    rows = _jsonl(out)
    final = {r["fact_id"]: r for r in rows}
    print(f"drafted ok {sum(1 for r in final.values() if r['refused'] is None)} of {len(seeds)}; "
          f"spent ${ledger.spent:.3f}")  # fmt: skip
    return 0


async def _votes(gws: Sequence[LlmGateway], listing: str) -> list[list[int]] | None:
    async def one(gw: LlmGateway) -> list[int] | None:
        try:
            reply = await gw.llm_extract(cq.JUDGE_SYSTEM, listing, cq.JudgeReply,
                                         CallScope("GLOBAL", str(uuid4())))  # fmt: skip
        except (OffSchemaError, OutputTruncatedError, GatewayError):
            return None
        return reply.same

    got = await asyncio.gather(*(one(gw) for gw in gws))
    return None if any(v is None for v in got) else [v for v in got if v is not None]


async def judge(args: argparse.Namespace) -> int:
    out, ledger = (
        args.out / "judged.jsonl",
        Ledger(args.out / "costs.jsonl", Decimal(str(args.budget))),
    )
    seeds = {r["fact_id"]: cq.Seed(**r) for r in _jsonl(args.out / "seeds.jsonl")}
    asked = {
        r["fact_id"]: r["question"]
        for r in _jsonl(args.out / "drafts.jsonl")
        if r["refused"] is None
    }
    done = {r["fact_id"] for r in _jsonl(out)}
    todo = [f for f in asked if f not in done]
    settings = get_settings()
    open_pool, sealed_pool = await cp.pools(settings)
    async with httpx.AsyncClient(timeout=300) as http:
        local = LlmGateway(settings, http, ledger.sink)
        queries = {
            f: " ".join(x for x in (seeds[f].class_label, seeds[f].group) if x) for f in todo
        }
        vecs = await cp.vectors(
            local, [*sealed_pool, *queries.values()], args.out / "vectors.jsonl"
        )
        gws = [_gateway(a, http, ledger) for a in cq.JUDGES]
        for f in todo:
            if ledger.over():
                print("budget reached", file=sys.stderr)
                return 1
            s = seeds[f]
            pool = sealed_pool if s.split == "sealed" else open_pool
            names = cp.shortlist(s.class_label, vecs[queries[f]], list(pool), vecs)
            votes = await _votes(gws, cq.judge_listing(asked[f], s.class_label, names))
            if votes is None:
                continue  # a judge failed: asked again on the next run
            labels = list(dict.fromkeys([s.class_label, *cq.agreed(names, votes)]))
            answers = [{"label": x, "carriers": sorted(cp.carriers_of(pool, x) | ({s.carrier} if x == s.class_label else set()))}
                       for x in labels]  # fmt: skip  # noqa: E501
            _append(out, {"fact_id": f, "names": names, "votes": votes, "answers": answers})
    print(f"judged {len(_jsonl(out))} of {len(asked)}; spent ${ledger.spent:.3f}")
    return 0


async def _findable(search: Search, label: str, carrier: str, state: str) -> bool:
    if carrier not in search.ids:
        return False
    hits = await search.run(label, (state,), carrier, 20)
    return any(cq.is_hit({label: {carrier}}, search.carrier(h), f"{h.display_path} {h.text}",
                         h.jurisdiction_match) for h in hits)  # fmt: skip


async def _question(
    search: Search, s: cq.Seed, text: str, answers: list[dict[str, Any]]
) -> dict[str, Any]:
    for a in answers:
        found = await asyncio.gather(
            *(_findable(search, a["label"], c, s.state) for c in a["carriers"])
        )
        a["findable"] = [c for c, ok in zip(a["carriers"], found, strict=True) if ok]
    return {"id": s.fact_id, "split": s.split, "question": text, "style": s.style, "state": s.state,
            "line": s.line, "label_in_question": cq.label_in_question(text, s.class_label),
            "seed": {k: v for k, v in asdict(s).items() if k in ("carrier", "file", "page", "class_label",
                                                                   "group", "wording")},
            "answers": answers}  # fmt: skip


def _decide(qs: list[dict[str, Any]], decisions: Path | None) -> list[dict[str, Any]]:
    """A person's word wins: {"id", "drop": true} or {"id", "remove": [names]} (decisions.jsonl)."""
    rules = {r["id"]: r for r in _jsonl(decisions)} if decisions else {}
    out = []
    for q in qs:
        r = rules.get(q["id"], {})
        if not r.get("drop"):
            q["answers"] = [a for a in q["answers"] if a["label"] not in set(r.get("remove", []))]
            out.append(q)
    return out


async def approve(args: argparse.Namespace) -> int:
    seeds = [cq.Seed(**r) for r in _jsonl(args.out / "seeds.jsonl")]
    asked = {
        r["fact_id"]: r["question"]
        for r in _jsonl(args.out / "drafts.jsonl")
        if r["refused"] is None
    }
    judged = {r["fact_id"]: r["answers"] for r in _jsonl(args.out / "judged.jsonl")}
    built: dict[str, list[dict[str, Any]]] = defaultdict(list)

    async def body(search: Search) -> None:
        for s in seeds:
            if s.fact_id in judged and s.fact_id in asked:
                built[s.split].append(
                    await _question(search, s, asked[s.fact_id], judged[s.fact_id])
                )

    await _with_search(get_settings(), body)
    kept: dict[str, list[dict[str, Any]]] = {}
    for split in SPLITS:
        qs = _decide(
            [q for q in built[split] if any(a["findable"] for a in q["answers"])], args.decisions
        )
        qs = cq.keep_distinct(qs)
        kept[split] = qs if split == "development" else cq.drop_overlap(qs, kept["development"])
        kept[split] = kept[split][: FINAL_CAP[split]]
        path = args.out_dir / f"eval_class_questions_{split}.jsonl"
        path.write_text("".join(json.dumps(q) + "\n" for q in kept[split]))
        print(f"{split}: built {len(built[split])}, kept {len(kept[split])} -> {path}")
    return 0


def parse(argv: Iterable[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build the class-question test.")
    p.add_argument("step", choices=("plan", "draft", "judge", "approve"))
    p.add_argument("--out", type=Path, required=True, help="working directory (resumable)")
    p.add_argument("--budget", type=float, default=3.0, help="dollars, all model steps together")
    p.add_argument(
        "--out-dir", type=Path, default=Path("ops"), help="where approve writes the test"
    )
    p.add_argument("--decisions", type=Path, default=None, help="a person's drops and removals")
    a = p.parse_args(list(argv))
    a.out.mkdir(parents=True, exist_ok=True)
    return a


def main(argv: Iterable[str]) -> int:
    args = parse(argv)
    step = {"plan": plan, "draft": draft, "judge": judge, "approve": approve}[args.step]
    return asyncio.run(step(args))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
