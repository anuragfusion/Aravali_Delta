"""The test written by people. Each verdict saved from the console (aravali-console/feedback/feedback.jsonl)
in which a person ticked the result(s) that answer the question becomes a test question: asked again
with the same filters, it scores where the ticked text now ranks among the matches and the "no states"
list. The ticked text is found again by its own words, since a chunk id changes with a re-derivation.
A verdict with nothing ticked is set aside (counted, never scored): it says what failed, not where the
answer is. Questions are split by the carrier of their evidence (ops/eval_splits.json).

    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.people_eval --feedback FILE --out DIR
"""

import argparse
import asyncio
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import httpx

from core.config.settings import DbRole, get_settings
from core.db import create_engine
from core.llm.client import LlmGateway
from core.models.context import TenantContext
from core.models.search import SearchRequest
from core.retrieval.filters import build_filters
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from ops.retrieval_eval import TENANT
from ops.state_eval import MemoEmbed

SPLITS = Path(__file__).with_name("eval_splits.json")
WORDS = 60  # the expected text's first words that are looked for
FOUND = 0.8  # share of them a result must hold: a re-chunked boundary may cut a few


@dataclass(frozen=True)
class Expected:
    carrier: str | None
    file: str | None
    page: int | None
    text: str


@dataclass(frozen=True)
class PeopleQuestion:
    id: str
    query: str
    states: tuple[str, ...]
    carrier_ids: tuple[str, ...]
    k: int
    verdict: str  # right | partly | wrong, as the person judged the answer they saw
    expected: tuple[Expected, ...]
    split: str


def split_of(carrier: str | None, splits: Mapping[str, Sequence[str]]) -> str:
    for name, carriers in splits.items():
        if carrier is not None and carrier in carriers:
            return name
    return "unassigned"


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def matches(expected: Expected, hit: str) -> bool:
    want = _words(expected.text)[:WORDS]
    if not want:
        return False
    have = Counter(_words(hit))
    held = sum(min(n, have[w]) for w, n in Counter(want).items())
    return held / len(want) >= FOUND


def _question(r: Mapping[str, Any], splits: Mapping[str, Sequence[str]]) -> PeopleQuestion:
    req, f = r["request"], r["request"].get("filters", {})
    key = json.dumps(
        [req["query"], sorted(f.get("jurisdictions", [])), sorted(f.get("carrier_ids", []))]
    )
    expected = tuple(
        Expected(t.get("carrier"), t.get("file"), t.get("page"), t["text"]) for t in r["answering"]
    )
    return PeopleQuestion(
        hashlib.sha1(key.encode()).hexdigest()[:12], req["query"], tuple(f.get("jurisdictions", [])),
        tuple(f.get("carrier_ids", [])), int(req.get("k", 8)), r["verdict"], expected,
        split_of(expected[0].carrier, splits),
    )  # fmt: skip


def load_people_questions(
    path: Path, splits: Mapping[str, Sequence[str]]
) -> tuple[list[PeopleQuestion], list[dict[str, Any]]]:
    """(questions, set aside). The same question asked again keeps its latest verdict."""
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    latest: dict[str, tuple[str, PeopleQuestion]] = {}
    aside: list[dict[str, Any]] = []
    for r in rows:
        if not r.get("answering"):
            aside.append(r)
            continue
        q = _question(r, splits)
        if q.id not in latest or r["at"] >= latest[q.id][0]:
            latest[q.id] = (r["at"], q)
    return [q for _, q in latest.values()], aside


def first_rank(expected: Sequence[Expected], texts: Sequence[str]) -> int | None:
    for rank, text in enumerate(texts, start=1):
        if any(matches(e, text) for e in expected):
            return rank
    return None


def summarise(rows: Sequence[dict[str, Any]], aside: int) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[r["split"]].append(r)
    out: dict[str, Any] = {"set_aside_without_a_tick": aside}
    for split, g in sorted(groups.items()):
        ranks = [r["rank"] for r in g]
        out[split] = {"n": len(g)} | {
            f"recall@{at}": round(sum(1 for x in ranks if x is not None and x <= at) / len(g), 4)
            for at in (1, 5, 10)
        }
    return out


async def _ask(deps: RetrievalDeps, q: PeopleQuestion) -> dict[str, Any]:
    carriers = tuple(UUID(c) for c in q.carrier_ids)
    req = SearchRequest(
        q.query, build_filters(q.states, carriers), max(q.k, 10), with_unstated=True
    )
    res = await retrieve(deps, TenantContext(TENANT), req, str(uuid4()))
    texts = [f"{h.display_path} {h.text}" for h in (*res.hits, *res.unstated)]
    return {**asdict(q), "rank": first_rank(q.expected, texts)}


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    splits = json.loads(args.splits.read_text())["splits"]
    questions, aside = load_people_questions(args.feedback, splits)
    engine = create_engine(settings, DbRole.API)

    async def sink(_record: object) -> None:  # spend records dropped: the test writes nothing
        return None

    async with httpx.AsyncClient(timeout=120) as http:
        gateway = cast(LlmGateway, MemoEmbed(LlmGateway(settings, http, sink)))
        deps = RetrievalDeps(engine, gateway, settings)
        rows = [await _ask(deps, q) for q in questions]
    await engine.dispose()
    summary = summarise(rows, len(aside))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "outcomes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Recall on the questions people asked and marked.")
    p.add_argument("--feedback", type=Path, required=True, help="the console's feedback.jsonl")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--splits", type=Path, default=SPLITS)
    return p.parse_args(argv)


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
