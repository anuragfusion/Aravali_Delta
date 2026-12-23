"""Pure rules for the test-only assistant: which route a question takes, and which written sentences
may be shown. No IO and no model, so every rule has an exact test.

Weaker than the answer lab's quote check, on purpose (a detailed answer cannot quote every line): a
number must be in a cited chunk, but its meaning there is not checked. The page says so."""

import re
from collections.abc import Iterable, Mapping, Sequence

from ops.answer_check import _STATE_TALK, Source, numbers, squash

ROUTE = {
    "meaning": "general", "outside": "outside", "needs_underwriter": "both", "client": "both",
    "list_carriers": "carrier", "verdict": "carrier", "rule_or_amount": "carrier",
}  # fmt: skip
OUTSIDE = "This assistant answers commercial insurance questions: ask about a carrier, a line, a business or a term."
ONE_RISK = "No guide can decide one specific risk: ask the market you place with. What the guides say follows."
UNREADABLE = "listed (level not readable)"
CITE = re.compile(r"\[((?:[SVL]\d+)(?:\s*[,;]\s*[SVL]\d+)*)\]")
_PAGE = re.compile(r"(?<=\d),?\s*(?:pages?|p\.)\s*[\d–-]+(?=[^\[\]]*\])")  # "[V5, page 32]"
_PRICE = re.compile(r"\b(premium|cost|price|rate|fee|minimum)s?\b[^.]{0,30}\$|\$[\d,.]+\w*\s*(a|per|every) (year|month)\b", re.I)  # fmt: skip
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z*\"“])")
_WORDS = {w: str(i) for i, w in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)}  # fmt: skip
_WORD = re.compile(rf"\b({'|'.join(_WORDS)})\b", re.I)
_GENERIC = re.compile(r"^the | (insurance( group| companies)?|group|north america|national insurance|specialty)$", re.I)  # fmt: skip
_ASKS = re.compile(r"^(ask|confirm|check|whether|how)\b|\b(do|does|did) not (say|state|specify|mention|address)\b", re.I)  # fmt: skip
_CONFIRMS = re.compile(r"\bstates? (is |are )?confirmed\b|\bconfirmed (for|in)\b")
_LEVEL = re.compile(r"\b(target|acceptable|restrict|decline)")
_VERDICT = re.compile(r"^.* \((\w+)\), business class (.*?): (\w+)\.\s*(.*)$", re.S)
_MONEY = re.compile(r"[$%]|\bpercent\b|\b(million|billion)\b", re.I)


def route_for(intent: str | None, unsure: bool, specific: bool) -> str:
    """The model names the intent, code picks the route. `general` and `outside` skip the guides, so
    both are refused when the question names a carrier, a place or a business (`specific`) or the
    model is unsure: the dangerous mistake is the one that skips a guide."""
    route = "both" if intent is None or unsure else ROUTE.get(intent, "both")
    return "both" if specific and route in ("general", "outside") else route


def short_names(carriers: Iterable[str]) -> dict[str, str]:
    """The name a person writes -> the carrier: "AXIS", "Hartford", "Berkshire Hathaway"."""
    out: dict[str, str] = {}
    for full in carriers:
        short = full
        while (cut := _GENERIC.sub("", short).strip()) != short and cut:
            short = cut
        out[squash(full)] = full
        out[squash(short)] = full
    return out


def named(text: str, names: Mapping[str, str]) -> set[str]:
    low = squash(text)
    return {full for key, full in names.items() if re.search(rf"\b{re.escape(key)}\b", low)}


def cites(text: str) -> list[str]:
    return [c.strip() for group in CITE.findall(text) for c in re.split("[,;]", group)]


def _numbers(text: str) -> set[float]:
    return numbers(_WORD.sub(lambda m: _WORDS[m[1].lower()], text))


def check_carrier_line(
    line: str, sources: Mapping[str, Source], names: Mapping[str, str], question: str
) -> tuple[str, list[str]]:
    """The line with unproven sentences removed, and why each was. A sentence with no citation of its
    own leans on the others in its line. When the first one goes the whole line goes: the rest would
    be left talking about nobody."""
    line = _PAGE.sub("", line)
    body = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line)
    lead = line[: len(line) - len(body)]
    shared, asked = cites(body), _numbers(question)
    sentences = _SENTENCE.split(body)
    kept: list[str] = []
    why: list[str] = []
    for i, sentence in enumerate(sentences):
        problem = _problem(sentence, cites(sentence) or shared, sources, names, asked)
        if problem is None:
            kept.append(sentence)
            continue
        why.append(f"{sentence} ({problem})")
        if not kept:
            why += [f"{s} (it leans on a removed sentence)" for s in sentences[i + 1 :]]
            break
    return (lead + " ".join(kept) if kept else ""), why


def _problem(
    text: str, ids: list[str], sources: Mapping[str, Source], names: Mapping[str, str], asked: set[float]
) -> str | None:  # fmt: skip
    if unknown := [i for i in ids if i not in sources]:
        return f"cites a source it was not given: {', '.join(unknown)}"
    plain = CITE.sub(" ", text)
    used = [sources[i] for i in ids]
    given = asked.union(*(_numbers(s.text) for s in used))
    if extra := _numbers(plain) - given:
        return f"a number is in no cited source: {sorted(extra)}"
    unproven = named(plain, names) - {s.carrier for s in used}
    if unproven and not _ASKS.search(plain.strip(" *")):
        return f"names {', '.join(sorted(unproven))} without a source from it"
    if wrong := _wrong_level(plain, ids, used):
        return f"the verdict it cites does not say {wrong}"
    if _STATE_TALK.search(squash(plain)) or _CONFIRMS.search(squash(plain)):
        return "speaks about state confirmation, which only code may do"
    return None


def _wrong_level(plain: str, ids: list[str], used: list[Source]) -> str | None:
    """A sentence resting only on SQL verdicts must use their own level words."""
    if not ids or any(i[0] != "V" for i in ids):
        return None
    told = " ".join(s.text for s in used).lower()
    return next((w for w in _LEVEL.findall(plain.lower()) if w not in told), None)


def check_general_line(
    line: str,
    names: Mapping[str, str],
    places: Iterable[str] = (),
    question: str = "",
    teaching: bool = False,
) -> str | None:
    """General knowledge has no source to prove it, so it may not touch what only a guide can say,
    nor one state's law: it told a user Texas makes most employers buy workers' comp (2026-12-17).
    `teaching`: the question is only what a term means, so a worked example may have figures; a price
    may not."""
    if who := named(line, names):
        return f"names {', '.join(sorted(who))}"
    example = teaching and not _PRICE.search(line)
    if (
        _MONEY.search(line) and not example and _numbers(line) - _numbers(question)
    ):  # the user's own $2M is fine
        return "gives an amount"
    if where := [p for p in places if re.search(rf"\b{re.escape(p)}\b", line)]:
        return f"speaks for {where[0]}: a state's rules are not general knowledge"
    return None


def group_verdicts(verdicts: Iterable[Source]) -> list[Source]:
    """One source per carrier, page, state status, guide date and placement, one line per business
    class: 46 single verdicts were too many to read, for a person or a model. A class listed with no
    readable level stays, said so: dropping it hid a carrier that lists the class, and naming a level
    would be a guess. Date, placement and page link are code's and split a group: merged, they were lost (2026-12-23)."""
    groups: dict[tuple[str, ...], dict[str, list[str]]] = {}
    for s in verdicts:
        if m := _VERDICT.match(s.text):
            level = UNREADABLE if m[3] == "unknown" else m[3]
            said = f"{m[1]} {level}" + (f" ({m[4].strip()})" if m[4].strip() else "")
            # code's, kept apart
            key = (s.carrier, s.where, s.state_note, s.dated, s.placement, s.link)
            rows = groups.setdefault(key, {})
            rows.setdefault(m[2], []).append(said)
    return [
        Source(
            f"V{i}", carrier, where, note, "\n".join(f"{c}: {', '.join(v)}" for c, v in rows.items()),
            dated=dated, placement=held, link=link,
        )
        for i, ((carrier, where, note, dated, held, link), rows) in enumerate(groups.items(), 1)
    ]  # fmt: skip


def verdict_cap(intent: str | None, most: int) -> int | None:
    """A list or client question shows every carrier: a cut there would drop one without a word. Used for both
    caps, classes and verdicts: at 15 classes a restaurant list showed 8 of the 12 carriers that print
    one (2026-12-22); none costs 0.6s more."""
    return None if intent in ("list_carriers", "client") else most


def no_list_line(asked: Sequence[str], states: Sequence[str]) -> str:
    """Written by code when a list has no rows. It is about our tables, never the market, and never
    "no guide": a guide's page text can name what its tables do not (aviation, 2026-12-22)."""
    where = ", ".join(states) or "the agency's licensed states"
    return (
        f"The tables read from our guides have no {', '.join(asked) or 'such'} rows for {where}, so code "
        "cannot list carriers for it. That is our library, not the market: check the guide text "
        "below and ask the markets you place with."
    )


def limit_rows(in_sql: Iterable[bool], most: int) -> list[int]:
    """Positions to keep: at most `most` chunks whose verdict SQL already holds, best first. Hundreds of
    near-equal class rows buried the prose that states limits (rank 100, measured 2026-12-17)."""
    out, rows = [], 0
    for i, known in enumerate(in_sql):
        rows += known
        if not known or rows <= most:
            out.append(i)
    return out
