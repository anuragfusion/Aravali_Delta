"""Test only: a stand-in for FBSPL AI, to see what answers our retrieval can support.

Aravali itself never writes an answer (docs/10). This lives in ops/, is imported by nothing in api/,
core/ or worker/, adds no task, and uses the dev `bakeoff-*` gateway alias. The model reads the
question and writes claims; code finds the sources, proves every claim and sets every state note."""

import asyncio
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from core.config.settings import TaskConfig
from core.config.tasks import Task
from core.db import plain_session, tenant_session
from core.db.repositories.spend import insert_spend
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.search import JURISDICTION_BLIND_MODES, Filters, Hit, SearchRequest
from core.models.spend import SpendRecord
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from core.retrieve_all import RetrieveRequest, resolve_request
from core.review import build_embedder
from ops.answer_check import (
    CONFIRMED,
    UNCONFIRMED,
    Checked,
    ModelAnswer,
    Source,
    check_claim,
    closest_per_carrier,
    match_classes,
    novel_first,
)
from ops.answer_lines import fetch_lines, list_claims, with_verdicts
from ops.assistant_check import verdict_cap
from ops.query_ui import API, CTX, SVC, S

MODEL = "bakeoff-claude-haiku-5-5"
# owner: $2 on 2026-12-17, raised to $4 on 2026-12-22; every run together, the file below remembers it
BUDGET_USD = Decimal("4")
SPENT = Path(".dev/answer_lab_spent_usd")
PER_CARRIER = 3  # restaurant client in Texas: the same 10 carriers as no cap, a quarter of the rows (2026-12-22)
K, POOL = 10, 100  # 100: for one question the best 40 were all the same small print (2026-12-17)
TERRITORIES = frozenset({"US-AS", "US-GU", "US-MP", "US-PR", "US-VI"})
PRICE_IN, PRICE_OUT = Decimal(3), Decimal(15)  # per million, only when the gateway reports no cost

# carrier_as_written stays last: second in the list, it moved a client question to list_carriers
# in 5 of 8 reads, against 1 of 8 last (2026-12-22)
READ = """You turn an insurance agent's question into search filters. Return JSON:
{"carrier": one name copied exactly from CARRIERS, or null,
 "states": [codes like "US-TX" or "CA-ON", only for places the question names],
 "lines": [codes copied from LINES, only for lines the question names],
 "class_phrases": [up to 4 short names for the type of business or property asked about: the words used, then how an
 insurance guide would print it, e.g. "law firm" -> "law office", "lawyers", "attorneys"; the last one always the shortest, one or two words],
 "intent": the one INTENT below that the question asks for, or null when none fits,
 "intent_sure": true only when the question clearly asks for that one intent and could not be read as another,
 "carrier_as_written": the carrier's name exactly as the question writes it, even misspelled or not in CARRIERS, or null}
Return only these seven keys. INTENT is one of these words:
- meaning: what an insurance term means or how insurance works
- list_carriers: a list: which carriers write a line or a type of business, or which lines one carrier writes
- verdict: whether a named carrier will write, cover or accept a type of business
- rule_or_amount: a carrier's rule, limit, amount, premium, deductible, date or required item
- client: describes one client and asks who could take it or what is needed
- needs_underwriter: a decision on one specific risk that no guide can give: to bind it, to price it, an exception
- outside: not about commercial insurance
LOB and LOBs mean line of business, never a type of business. A line of business is not a type of business.
Use null or [] for anything the question does not name. Never guess a carrier or a state."""
WRITE = """You answer an insurance agent's question using only the numbered SOURCES. Return JSON:
{"claims": [{"text": one short plain sentence, "source": the source id, "quote": words copied exactly from that source}]}
Rules: every claim answers the question directly. The quote must contain every number in the text.
Use one source per claim. Do not mention states unless the quote does. For a verdict source, use its own word
(target, acceptable, restricted, declined). If sources give different values for different products, give one
claim for each and name the product. If the sources do not answer the question, return {"claims": []}. At most 6 claims."""


Intent = Literal[
    "meaning",
    "outside",
    "needs_underwriter",
    "client",
    "list_carriers",
    "verdict",
    "rule_or_amount",
]
VERDICT_INTENTS = frozenset({"list_carriers", "client", "verdict"})


class Understood(BaseModel):
    model_config = ConfigDict(extra="forbid")
    carrier: str | None = None
    states: list[str] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    class_phrases: list[str] = Field(default_factory=list)
    intent: Intent | None = None
    intent_sure: bool = False
    carrier_as_written: str | None = None

    @property
    def names_something(self) -> bool:
        """A carrier (known or not), a place or a business: such a question never skips the guides."""
        return bool(self.carrier or self.carrier_as_written or self.states or self.class_phrases)


@dataclass(frozen=True)
class Reference:
    carriers: dict[str, UUID]
    lines: dict[str, str]
    states: frozenset[str]
    labels: tuple[tuple[UUID, str], ...]
    places: tuple[str, ...] = ()  # state and province names
    place_codes: dict[str, str] = field(default_factory=dict)  # name -> code


@dataclass(frozen=True)
class Asked:
    """The question after code has checked the model's reading of it against the database."""

    carrier: str | None
    states: tuple[str, ...]
    lines: tuple[str, ...]
    classes: tuple[str, ...]
    ignored: tuple[str, ...] = ()
    wants_lines: bool = False  # a list question: SQL answers it, no model writes
    wants_verdict: bool = False  # a "will they write it" question: code states every SQL verdict
    intent: Intent | None = None  # the model's reading; code derives the two above from it
    intent_unsure: bool = False
    phrases: tuple[str, ...] = ()  # the model's class phrases, before any cap: for reports
    unknown_carrier: str | None = None  # named in the question, held by no guide of ours


@dataclass
class Result:
    question: str
    asked: Asked
    sources: list[Source]
    checked: list[Checked]
    ms: dict[str, float] = field(default_factory=dict)
    cost: Decimal = Decimal(0)

    @property
    def kept(self) -> list[Checked]:
        return [c for c in self.checked if c.problem is None]


class BudgetError(RuntimeError):
    pass


def spent() -> Decimal:
    return Decimal(SPENT.read_text()) if SPENT.exists() else Decimal(0)


class Lab:
    def __init__(self, http: httpx.AsyncClient) -> None:
        wide = S.model_copy(update={"retrieval_candidates": POOL})
        self.deps = RetrievalDeps(API, build_embedder(API, S, http).gateway, wide)
        models = {**S.task_models, Task.EXTRACT: TaskConfig(alias=MODEL)}
        s = S.model_copy(update={"task_models": models, "llm_timeout_seconds": 90.0})
        self.costs: dict[str, Decimal] = {}
        self.gateway = LlmGateway(s, http, self._sink)

    async def _sink(self, r: SpendRecord) -> None:
        guess = (r.prompt_tokens * PRICE_IN + r.completion_tokens * PRICE_OUT) / 1_000_000
        cost = r.cost or guess
        key = str(r.trace_id)
        self.costs[key] = self.costs.get(key, Decimal(0)) + cost
        SPENT.parent.mkdir(exist_ok=True)
        SPENT.write_text(str(spent() + cost))  # no await between read and write: calls cannot mix
        async with tenant_session(API, CTX) as ses:
            await insert_spend(ses, r)

    async def llm_read_question(self, q: str, ref: Reference, scope: CallScope) -> Asked:
        data = f"CARRIERS: {'; '.join(ref.carriers)}\nLINES: {'; '.join(f'{c} = {n}' for c, n in ref.lines.items())}\nQUESTION: {_safe(q)}"
        u = await self._call(READ, data, Understood, scope)
        return validate(u, ref)

    async def llm_answer(self, q: str, sources: list[Source], scope: CallScope) -> ModelAnswer:
        body = "\n\n".join(f"[{s.sid}] {s.carrier}, {s.where}\n{_safe(s.text)}" for s in sources)
        return await self._call(
            WRITE, f"SOURCES\n{body}\n\nQUESTION: {_safe(q)}", ModelAnswer, scope
        )

    async def _call[M: BaseModel](
        self, system: str, data: str, schema: type[M], scope: CallScope
    ) -> M:
        if spent() >= BUDGET_USD:
            raise BudgetError(f"The ${BUDGET_USD} test budget is used up (${spent():.2f} spent).")
        return await self.gateway.llm_extract(system, data, schema, scope)

    async def ask(self, q: str, hidden: bool, asked: Asked | None = None) -> Result:
        """`hidden`: also use chunks the product hides today, each marked "state not confirmed"."""
        scope, ms, t = CallScope(CTX.tenant_id, str(uuid4())), {}, time.perf_counter()
        ref = await fetch_reference()
        if asked is None:
            asked = await self.llm_read_question(q, ref, scope)
            ms["understand"] = _lap(t)
        t = time.perf_counter()
        sources = await self.find(q, asked, ref, hidden)
        ms["find"] = _lap(t)
        t = time.perf_counter()
        listed = list_claims(sources)
        if listed:
            reply = ModelAnswer(claims=listed)
        else:
            reply = await self.llm_answer(q, sources, scope) if sources else ModelAnswer()
        ms["write"] = _lap(t)
        by_id = {s.sid: s for s in sources}
        checked = [check_claim(c, by_id, ref.carriers) for c in reply.claims]
        if asked.wants_verdict:
            checked = with_verdicts(checked, sources)
        return Result(q, asked, sources, checked, ms, self.costs.pop(scope.trace_id, Decimal(0)))

    async def find(self, q: str, a: Asked, ref: Reference, hidden: bool) -> list[Source]:
        who = (ref.carriers[a.carrier],) if a.carrier else ()
        names = {str(i): n for n, i in ref.carriers.items()}
        verdicts, licensed = await fetch_verdicts(a, who, names, ref, verdict_cap(a.intent, 20))
        states = a.states or licensed
        if states and a.wants_lines:
            verdicts += await fetch_lines(who, a.lines, states, _domestic(states))
        if not hidden and not states:
            return verdicts
        filters = Filters(() if hidden else states, who)
        found = await retrieve(self.deps, CTX, SearchRequest(q, filters, POOL), str(uuid4()))
        return verdicts + to_sources(found.hits, states, names)


def _domestic(states: tuple[str, ...]) -> bool:
    return all(s.startswith("US-") and s not in TERRITORIES for s in states)


def _lap(start: float) -> float:
    return round((time.perf_counter() - start) * 1000)


def _safe(value: str) -> str:
    return value.replace("</data>", "< /data>").replace("<data>", "< data>")


def validate(u: Understood, ref: Reference, max_classes: int = 6) -> Asked:
    """Pure. Only names the database holds survive; a class is found among the printed names."""
    carrier = u.carrier if u.carrier in ref.carriers else None
    states = tuple(dict.fromkeys(s.upper() for s in u.states if s.upper() in ref.states))
    lines = tuple(dict.fromkeys(x for x in u.lines if x in ref.lines))
    who = ref.carriers[carrier] if carrier else None
    classes = _pick_classes(u, [x for x in ref.labels if who in (None, x[0])], max_classes)
    ignored = [x for x in (*u.states, *u.lines) if x.upper() not in (*states, *lines)]
    unknown = None if carrier else (u.carrier_as_written or u.carrier)
    if unknown:
        ignored.append(unknown)
    wants_lines = u.intent == "list_carriers" and not u.class_phrases and bool(carrier or lines)
    return Asked(
        carrier, states, lines, tuple(classes), tuple(ignored), wants_lines,
        u.intent in VERDICT_INTENTS, u.intent, not u.intent_sure, tuple(u.class_phrases[:4]), unknown,
    )  # fmt: skip


def _pick_classes(u: Understood, labels: list[tuple[UUID, str]], most: int) -> list[str]:
    """A client question: each carrier's closest few. A list: every match. Else the closest overall."""
    if u.intent == "client":
        return closest_per_carrier(u.class_phrases[:4], labels, PER_CARRIER)
    return match_classes(u.class_phrases[:4], [n for _, n in labels], verdict_cap(u.intent, most))


def to_sources(
    hits: tuple[Hit, ...], states: tuple[str, ...], names: dict[str, str], k: int = K
) -> list[Source]:
    """Pure. A chunk confirmed for another state is never used; one naming no state is used only for
    a US state (every guide here is a US one) and says so. Repeated text is sent once."""
    out: list[Source] = []
    seen: set[str] = set()
    domestic = _domestic(states)
    for h in (hits[i] for i in novel_first([h.text for h in hits])):
        blind = h.jurisdiction_mode in JURISDICTION_BLIND_MODES
        usable = domestic if blind else bool(set(h.jurisdictions) & set(states))
        if not usable or h.text in seen:
            continue
        seen.add(h.text)
        note = (
            UNCONFIRMED
            if blind
            else f"{CONFIRMED}: {', '.join(sorted(set(h.jurisdictions) & set(states)))}"
        )
        out.append(
            Source(
                f"S{len(out) + 1}",
                names.get(str(h.carrier_id), "?"),
                f"page {h.page_start}",
                note,
                h.text,
                h.display_path,
                str(h.effective_date.year) if h.effective_date else "",
            )
        )
        if len(out) == k:
            break
    return out


async def fetch_reference() -> Reference:
    async with plain_session(SVC) as ses:
        carriers = {
            n: UUID(str(i))
            for i, n in await ses.execute(
                text("SELECT carrier_id, name FROM carriers ORDER BY name")
            )
        }
        lines = {
            c: n
            for c, n in await ses.execute(
                text("SELECT lob_code, name FROM lines_of_business ORDER BY 1")
            )
        }
        places = {c: n for c, n in await ses.execute(text("SELECT code, name FROM jurisdictions"))}
        labels = await ses.execute(
            text(
                "SELECT DISTINCT a.carrier_id, a.class_label FROM appetite_rows a JOIN chunk_ledger c"
                " ON c.chunk_id = a.source_chunk_id WHERE a.state = 'live' AND c.state = 'live'"
                " AND a.tenant_id = 'GLOBAL' AND a.class_label IS NOT NULL"
            )
        )
        pairs = tuple((UUID(str(c)), n) for c, n in labels)
        named = {n: c for c, n in places.items()}
        return Reference(carriers, lines, frozenset(places), pairs, tuple(places.values()), named)


async def fetch_verdicts(
    a: Asked, who: tuple[UUID, ...], names: dict[str, str], ref: Reference, cap: int | None = 20
) -> tuple[list[Source], tuple[str, ...]]:
    """The SQL half, through the product's own resolver, one printed class at a time. The same verdict
    in several states is one source. Also returns the states asked (the licensed set when none was)."""
    reqs = [RetrieveRequest("-", a.states, who, a.lines, label) for label in a.classes or (None,)]
    done = await asyncio.gather(*(resolve_request(API, S, CTX, r) for r in reqs))
    grouped: dict[tuple[str, str, str, str], list[str]] = {}
    for req, r in zip(reqs, done, strict=True):
        for lob, m in r.resolution.by_lob.items():
            for x in m.results:
                w = x.fact.winner
                if w is None or w.value == "not_applicable":
                    continue
                ev = r.evidence.get(w.statement_id)
                page = f"page {ev.hit.page_start}" if ev and ev.hit else "source retired"
                notes = " ".join(f"Note: {c.text}" for c in x.fact.conditions)
                line = f"{ref.lines.get(lob, lob)} ({lob}), business class {req.class_label}: {w.value}. {notes}".strip()
                note = CONFIRMED if x.fact.jurisdiction_status == "confirmed" else UNCONFIRMED
                if note == UNCONFIRMED and not _domestic((x.jurisdiction,)):
                    continue  # a US guide that names no state says nothing about Ontario
                grouped.setdefault((names.get(x.carrier_id, "?"), page, note, line), []).append(
                    x.jurisdiction
                )
    out = [
        Source(f"V{i}", c, f"verdict, {p}", f"{n}: {', '.join(st)}", t)
        for i, ((c, p, n, t), st) in enumerate(list(grouped.items())[:cap], 1)
    ]
    return out, done[0].jurisdictions
