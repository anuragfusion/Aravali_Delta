"""Pure checks for the test-only answer lab: what a model wrote is kept only when code can find it in
the source it names. No IO and no model here, so every rule has an exact test.

Not checked, and said on the page: whether the words around a right number mean the right thing."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

NOT_FOUND = "not found"
CONFIRMED, UNCONFIRMED = "state confirmed", "state not confirmed"
_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:(k|m|mm|b|thousand|million|billion)\d?)?\b", re.I)
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}
_END = re.compile(r"(ers|er|ing|ed|es|s|e|d)$")
# "store" is a word to match: dropped, "pet store" met 22 printed names (groomers, sitters), not 5 (2026-12-22)
_STOP_WORDS = "a an and or of the for in to with any business company shop".split()
# the state note is code's to write: a model once called a confirmed state "not confirmed" (2026-12-17)
_STATE_TALK = re.compile(r"\b(un|not |not be |isn't |cannot be )confirmed\b")
# "the sources do not say ..." can never be proved by a quote (2026-12-17: it sat under a right verdict)
_SOURCE_TALK = re.compile(
    r"\b(sources?|guides?)( \w+)? (do|does|did) not (say|state|specify|mention|confirm|show|address)\b"
)
_PLAIN = str.maketrans("‘’“”–—", "''\"\"--")  # one character each: positions do not move
_AMOUNT = re.compile(r"\$\s?\d[\d,.]*\s?[a-z]?|\d[\d.]*\s?%")
_NEW_SHARE = (
    0.35  # measured 2026-12-17 on Hartford small print, which differs only in company lists
)
_WITHOUT = re.compile(
    r"\b(no|not|non|without|except|excl\w*)\b[\s-]+\w+", re.I
)  # "Hotels - No Restaurant"
_MIN_QUOTE = 6  # shorter than this is in almost any text


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    source: str
    quote: str


class ModelAnswer(BaseModel):
    """Closed: the model cannot hand back a level, a state or anything it was not asked for."""

    model_config = ConfigDict(extra="forbid")
    claims: list[Claim] = Field(default_factory=list)


@dataclass(frozen=True)
class Source:
    """One thing the model may quote. `state_note` is set by code and never by the model."""

    sid: str
    carrier: str
    where: str
    state_note: str
    text: str
    path: str = ""  # where in the guide: title, table, row
    dated: str = ""  # the guide's own date, when it has one
    placement: str = (
        ""  # a verdict's licence, appointment and line of authority: code's, never the model's
    )
    link: str = ""  # the cited page at the address we read: on the page, never to the model


@dataclass(frozen=True)
class Checked:
    claim: Claim
    source: Source | None
    problem: str | None  # None: kept
    by_code: bool = False  # written from SQL by code, not by the model


def squash(text: str) -> str:
    return " ".join(text.lower().translate(_PLAIN).split())


def split_at(text: str, quote: str) -> tuple[str, str, str]:
    """Before, the quote as the source prints it, after. No match: all of the text is "before"."""
    words = [re.escape(w) for w in quote.translate(_PLAIN).split()]
    m = re.search(r"\s+".join(words), text.translate(_PLAIN), re.I) if words else None
    return (text[: m.start()], text[m.start() : m.end()], text[m.end() :]) if m else (text, "", "")


def novel_first(texts: Sequence[str]) -> list[int]:
    """The same order, with chunks that only repeat what is above them (small print) moved last.
    Nothing is dropped, and a chunk that adds a new amount never moves."""
    seen: set[tuple[str, ...]] = set()
    amounts: set[str] = set()
    first: list[int] = []
    last: list[int] = []
    for i, t in enumerate(texts):
        words = squash(t).split()
        runs = {tuple(words[j : j + 4]) for j in range(max(1, len(words) - 3))}
        money = set(_AMOUNT.findall(squash(t)))
        repeats = len(runs - seen) <= _NEW_SHARE * len(runs) and money <= amounts
        (last if repeats else first).append(i)
        seen |= runs
        amounts |= money
    return first + last


def numbers(text: str) -> set[float]:
    """Every number at its full size, so "$25K" and "$25,000" are the same number."""
    return {
        round(float(n.replace(",", "")) * _SCALE.get((unit or "").lower(), 1), 4)
        for n, unit in _NUM.findall(text)
    }


def stems(text: str) -> set[str]:
    """Rough word roots: roofer, roofers and roofing meet. For finding, never for proving."""
    return {_norm(w) for w in re.findall(r"[a-z]+", text.lower())} - _STOP


def _norm(word: str) -> str:
    """A root, then a final y as i: pharmacy meets pharmacies."""
    word = _root(word)
    return word[:-1] + "i" if len(word) > 4 and word[-1] == "y" else word


def _root(word: str) -> str:
    """Cut endings until nothing changes: a fixed number of cuts split "building" from "buildings"."""
    while len(word) > 4 and (cut := _END.sub("", word)) != word:
        word = cut
    return word


# compared as roots, so every form is one: "businesses" and "companies" were kept as words (2026-12-22)
_STOP = frozenset(map(_norm, _STOP_WORDS))


def check_claim(claim: Claim, sources: dict[str, Source], carriers: Iterable[str]) -> Checked:
    src = sources.get(claim.source)
    if src is None:
        return Checked(claim, None, f"names a source it was not given: {claim.source!r}")
    quote = squash(claim.quote)
    if len(quote) < _MIN_QUOTE or quote not in squash(src.text):
        return Checked(claim, src, "the quote is not in the source")
    if extra := numbers(claim.text) - numbers(claim.quote):
        return Checked(claim, src, f"a number is not in the quote: {sorted(extra)}")
    text = squash(claim.text)
    if _STATE_TALK.search(text):
        return Checked(claim, src, "speaks about state confirmation, which only code may do")
    if _SOURCE_TALK.search(text):
        return Checked(claim, src, "says what the sources do not say, which no quote can prove")
    for name in carriers:
        if name != src.carrier and re.search(rf"\b{re.escape(squash(name))}\b", text):
            return Checked(claim, src, f"names {name}, but the source is {src.carrier}")
    return Checked(claim, src, None)


def match_classes(
    phrases: Sequence[str], labels: Iterable[str], limit: int | None = 6
) -> list[str]:
    """Printed class names holding every word of a phrase, closest (fewest extra words) first."""
    wanted = [s for p in phrases if (s := stems(p))]
    scored = []
    for label in set(labels):
        have = stems(_WITHOUT.sub(" ", label))
        extras = [len(have - w) for w in wanted if w <= have]
        if extras:
            scored.append((min(extras), len(label), label))
    return [label for _, _, label in sorted(scored)[:limit]]


def closest_per_carrier(
    phrases: Sequence[str], labels: Iterable[tuple[UUID, str]], per: int
) -> list[str]:
    """Each carrier's `per` closest printed classes. A top 15 over all carriers let one that prints
    many subtypes take 6 places and left 4 of the 12 that print a restaurant class unread (2026-12-22)."""
    by: dict[UUID, list[str]] = {}
    for owner, label in labels:
        by.setdefault(owner, []).append(label)
    return list(dict.fromkeys(x for own in by.values() for x in match_classes(phrases, own, per)))


def grade(expected: str, kept: Sequence[str]) -> str:
    """Facts in `expected` are split by ';'. `missing` needs a person: the answer may still be right."""
    if squash(expected) == NOT_FOUND:
        return "pass" if not kept else "should say not found"
    if not kept:
        return "not found"
    answer = " ".join(kept)
    have_n, have_w = numbers(answer), stems(answer)
    parts = [p for p in expected.split(";") if p.strip()]
    ok = all(numbers(p) <= have_n and _words(p) <= have_w for p in parts)
    return "pass" if parts and ok else "missing"


def _words(part: str) -> set[str]:
    return stems(_NUM.sub(" ", part))
