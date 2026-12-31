"""The after-merge accuracy test's context step, kept as track B's record (in the repo since 2026-12-31, owner; its
rules are in DYNAMIC_RULES.md, "After-merge accuracy test", A2, on the owner's disk). For each question, what
Anurag's test assistant (ops/assistant.py, unchanged) would show its answer writer, from its own steps in its own
order (Assistant.guides): the whole-corpus search started at once, the question read (Haiku 5.5, its alias), the
clarify step, the route; on a carrier route its verdict rows, counted lines and chunks (_find), each rendered as
guides() renders it (_header + _safe(text)); on a general, outside or ask route, no passage. Nothing is answered
here: the passages go to dyn_acc.py answer.

Run from an arm's checkout, with that stack's host settings (as the 2026-12-30 loader was run):

    cd <arm checkout> && PYTHONPATH=$PWD <stack host env> <venv python> \
        <this folder>/after_merge/acc_context.py QUESTIONS OUT --arm NAME [--limit N] [--cap USD] [--jobs N]

QUESTIONS: dyn_acc.py questions output ({"qid", "set", "question"} per line). OUT: one JSON line per question; a
question already read in OUT is skipped, so a stopped run resumes; one that failed is read again (the last line for a
question wins). --cap: stop starting questions once the reading spend
of this run (the assistant's own cost record, Lab.costs) passes it.

The question read is the step's only model call (llm_extract, from Assistant._read). Every line keeps that reply
("reply"). --replay A_OUT (A10, owner 2026-12-31): no read is made; the reply A's line holds is handed back in its
place, and this arm's own validate, route_for, what_to_ask and _find run on it. Only questions A read without an
error are taken. A second model call within one question is an error."""

import argparse
import asyncio
import contextvars
import json
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from core.models.context import CallScope
from ops.answer_lab import _safe, fetch_reference
from ops.assistant import Assistant, _header
from ops.clarify import what_to_ask
from ops.query_ui import CTX

BOX: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("box")  # one question's reply, given or got


def hook(a: Assistant) -> None:
    """Wraps the reading gateway's llm_extract: records the reply, or hands back the given one without a call."""
    real = a.lab.gateway.llm_extract

    async def llm_extract(system: str, data_text: str, schema: Any, scope: CallScope, *more: Any, **kw: Any) -> Any:
        box = BOX.get()
        if "reply" in box:
            raise RuntimeError("a second model call within one question")
        if "given" in box:
            u = schema.model_validate(box["given"])
        else:
            u = await real(system, data_text, schema, scope, *more, **kw)
        box["reply"] = u.model_dump(mode="json")
        return u

    a.lab.gateway.llm_extract = llm_extract  # type: ignore[method-assign]


async def context(a: Assistant, ref: Any, q: str, given: dict[str, Any] | None = None) -> dict[str, Any]:
    """One question, as Assistant.guides() takes it up to the answer writer (no earlier turns)."""
    box: dict[str, Any] = {} if given is None else {"given": given}
    BOX.set(box)
    scope = CallScope(CTX.tenant_id, str(uuid4()))
    t = time.perf_counter()
    early = asyncio.create_task(a._search(q))
    try:
        read, asked, route = await a._read(q, (), ref, scope)
        ask = what_to_ask(asked, q, ref)
        route = "ask" if ask and ask.stops else route
        sources = [] if route in ("general", "outside", "ask") else await a._find(read, asked, ref, early)
    finally:
        if not early.done():
            early.cancel()
    passages = [_header(s) + _safe(s.text) for s in sources]
    return {
        "route": route, "read": read, "intent": asked.intent, "carrier": asked.carrier, "states": list(asked.states),
        "lines": list(asked.lines), "classes": list(asked.classes), "ask": ask.text if ask else None,
        "kinds": dict(Counter(s.sid[0] for s in sources)), "passages": passages, "chars": sum(map(len, passages)),
        "cost": float(a.lab.costs.get(scope.trace_id, 0)), "secs": round(time.perf_counter() - t, 1),
        "reply": box.get("reply"), "given": given is not None,
    }


async def main(args: argparse.Namespace) -> None:
    out = Path(args.out)
    done = {(r["set"], r["qid"]) for r in map(json.loads, out.open()) if r["route"] != "error"} if out.exists() else set()
    todo = [q for q in map(json.loads, open(args.questions)) if (q["set"], q["qid"]) not in done]
    given: dict[tuple[str, str], dict[str, Any]] = {}
    if args.replay:
        last = {(r["set"], r["qid"]): r for r in map(json.loads, open(args.replay))}
        given = {k: r["reply"] for k, r in last.items() if r["route"] != "error" and r.get("reply")}
        print(f"replay: {len(given)} readings from {args.replay}; {sum(k not in given for k in ((q['set'], q['qid']) for q in todo))} questions without one are left out")
        todo = [q for q in todo if (q["set"], q["qid"]) in given]
    todo = todo[: args.limit] if args.limit else todo
    code = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    print(f"arm {args.arm} at {code}: {len(done)} done, {len(todo)} to read")
    sem, spent, stop = asyncio.Semaphore(args.jobs), [0.0], asyncio.Event()
    async with httpx.AsyncClient(timeout=180) as http:
        a = Assistant(http)
        hook(a)
        ref = await fetch_reference()

        async def one(q: dict[str, Any]) -> None:
            async with sem:
                if stop.is_set():
                    return
                try:
                    c = await context(a, ref, q["question"], given.get((q["set"], q["qid"])) if args.replay else None)
                except Exception as e:  # recorded; a rerun reads it again
                    c = {"route": "error", "error": f"{type(e).__name__}: {e}"[:300], "passages": [], "chars": 0, "cost": 0.0}
                spent[0] += c["cost"]
                with out.open("a") as f:
                    f.write(json.dumps({"qid": q["qid"], "set": q["set"], "arm": args.arm, "code": code, **c}, ensure_ascii=False) + "\n")
                if args.cap is not None and spent[0] > args.cap:
                    stop.set()

        await asyncio.gather(*(one(q) for q in todo))
    rows = list({(r["set"], r["qid"]): r for r in map(json.loads, out.open())}.values())  # the last line wins
    print(f"read {len(rows)} in all; this run ${spent[0]:.4f}{' (stopped at the cap)' if stop.is_set() else ''}; routes "
          f"{dict(Counter(r['route'] for r in rows))}; errors {sum(r['route'] == 'error' for r in rows)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("questions")
    p.add_argument("out")
    p.add_argument("--arm", required=True)
    p.add_argument("--limit", type=int)
    p.add_argument("--cap", type=float)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--replay", help="arm A's OUT: hand back its readings instead of reading (A10)")
    asyncio.run(main(p.parse_args()))
