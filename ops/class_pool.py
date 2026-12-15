"""The printed class names a class question's answers are chosen from (ops/draft_class_questions.py): every
live appetite row's name and every confirmed fact's, with the carriers that print each, and their local
embeddings for the judges' shortlist. Sealed facts' names enter the pool of sealed questions only."""

import json
import math
from array import array
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.config.settings import DbRole, Settings
from core.db import create_engine, plain_session
from core.db.repositories.appetite import fetch_rows_for_verdicts
from core.db.repositories.documents import fetch_global_source_carriers
from core.llm.client import LlmGateway
from core.models.context import CallScope
from ops.class_questions import SHORTLIST, norm
from ops.retrieval_eval import carrier_ids

Pool = dict[str, set[str]]  # printed name (first spelling seen) -> carriers that print it


def _facts(split: str) -> list[dict[str, Any]]:
    path = Path(f"ops/eval_verdicts_{split}.jsonl")
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _add(pool: Pool, spelled: dict[str, str], label: str, carrier: str) -> None:
    key = norm(label)
    spelled.setdefault(key, label)
    pool.setdefault(spelled[key], set()).add(carrier)


async def pools(settings: Settings) -> tuple[Pool, Pool]:
    """(open pool, sealed pool): one name per spelling, compared as Aravali compares names."""
    service = create_engine(settings, DbRole.SERVICE)
    names = {v: k for k, v in (await carrier_ids(service)).items()}
    async with plain_session(service) as s:
        rows, by_source = await fetch_rows_for_verdicts(s), await fetch_global_source_carriers(s)
    await service.dispose()
    pool: Pool = {}
    spelled: dict[str, str] = {}
    for r in rows:
        car = names.get(by_source.get(r["source_id"]))  # type: ignore[arg-type]
        if r["class_label"] and car:
            _add(pool, spelled, r["class_label"], car)
    for f in _facts("development") + _facts("validation"):
        _add(pool, spelled, f["class_label"], f["carrier"])
    sealed: Pool = {k: set(v) for k, v in pool.items()}
    for f in _facts("sealed"):
        _add(sealed, spelled, f["class_label"], f["carrier"])
    return pool, sealed


async def vectors(gw: LlmGateway, texts: Sequence[str], cache: Path) -> dict[str, array[float]]:
    """Local embeddings, kept on disk: a stopped run does not embed twice."""
    have: dict[str, array[float]] = {}
    if cache.exists():
        for line in cache.read_text().splitlines():
            row = json.loads(line)
            have[row["t"]] = array("f", row["v"])
    todo = [t for t in dict.fromkeys(texts) if t not in have]
    for i in range(0, len(todo), 32):
        got = await gw.llm_embed(todo[i : i + 32], CallScope("GLOBAL", str(uuid4())))
        with cache.open("a") as f:
            for t, v in zip(todo[i : i + 32], got, strict=True):
                have[t] = array("f", v)
                f.write(json.dumps({"t": t, "v": [round(x, 5) for x in v]}) + "\n")
    return have


def _cos(a: array[float], b: array[float]) -> float:
    return float(
        sum(x * y for x, y in zip(a, b, strict=True))
        / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)) or 1.0)
    )


def shortlist(
    seed: str, query: array[float], names: Sequence[str], vecs: dict[str, array[float]]
) -> list[str]:
    """The seed's own name first, then the SHORTLIST nearest other names."""
    near = sorted((n for n in names if norm(n) != norm(seed)), key=lambda n: -_cos(query, vecs[n]))
    return [seed, *near[:SHORTLIST]]


def carriers_of(pool: Pool, label: str) -> set[str]:
    return set().union(*(v for k, v in pool.items() if norm(k) == norm(label)))
