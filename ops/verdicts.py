"""Test only: the verdict sources the test tools give the model, built by code from core's resolver
results. Pure: the database calls stay in ops/answer_lab.py `fetch_verdicts`."""

from collections.abc import Mapping, Sequence

from core.models.resolution import Placement
from core.retrieve_all import Resolved, RetrieveRequest
from ops.answer_check import CONFIRMED, UNCONFIRMED, Source

TERRITORIES = frozenset({"US-AS", "US-GU", "US-MP", "US-PR", "US-VI"})
RETIRED = "source retired"


def _domestic(states: tuple[str, ...]) -> bool:
    return all(s.startswith("US-") and s not in TERRITORIES for s in states)


def placement_words(p: Placement) -> str:
    """Pure. Licence, appointment and line of authority, never merged into one yes or no (invariant
    13). Each value is said as core gives it: a missing record is "not recorded", never "not held"."""
    kind = f" ({p.appointment_type})" if p.appointment == "held" and p.appointment_type else ""
    said = [w.replace("_", " ") for w in (p.licence, p.appointment, p.loa)]
    return f"licence {said[0]} · appointment {said[1]}{kind} · line of authority {said[2]}"


def verdict_sources(
    reqs: Sequence[RetrieveRequest],
    done: Sequence[Resolved],
    names: Mapping[str, str],
    lines: Mapping[str, str],
    cap: int | None,
) -> list[Source]:
    """Pure. One source per verdict, one request per printed class; the same verdict in several
    states is one source. A verdict whose chunk was retired after it was decided keeps its verdict,
    marked, with no page: it was true when decided (ADR 0030, ruling 5)."""
    grouped: dict[tuple[str, str, str, str, str], list[str]] = {}
    for req, r in zip(reqs, done, strict=True):
        for lob, m in r.resolution.by_lob.items():
            for x in m.results:
                w = x.fact.winner
                if w is None or w.value == "not_applicable":
                    continue
                note = CONFIRMED if x.fact.jurisdiction_status == "confirmed" else UNCONFIRMED
                if note == UNCONFIRMED and not _domestic((x.jurisdiction,)):
                    continue  # a US guide that names no state says nothing about Ontario
                ev = r.evidence.get(w.statement_id)
                page = f"page {ev.hit.page_start}" if ev and ev.hit else RETIRED
                notes = " ".join(f"Note: {c.text}" for c in x.fact.conditions)
                line = f"{lines.get(lob, lob)} ({lob}), business class {req.class_label}: {w.value}. {notes}"
                held = placement_words(x.placement)  # by state: a verdict splits where it differs
                key = (names.get(x.carrier_id, "?"), page, note, line.strip(), held)
                grouped.setdefault(key, []).append(x.jurisdiction)
    return [
        Source(f"V{i}", c, f"verdict, {p}", f"{n}: {', '.join(st)}", t, placement=h)
        for i, ((c, p, n, t, h), st) in enumerate(list(grouped.items())[:cap], 1)
    ]
