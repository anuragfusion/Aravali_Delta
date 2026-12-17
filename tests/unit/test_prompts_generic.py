"""A reader prompt never teaches a carrier's format (owner rule 2026-12-14).

No carrier name (seeds/carriers.csv names and aliases, the fixtures' carriers, the level table's
carriers), and no wording a real document prints: the legend, heading and lob wordings of the recorded
replies (tests/fixtures/reader_replies) and every word of the old carrier level table
(tests/fixtures/carrier_level_words.csv), carrier-keyed rows included. Both sides go through the reader's `norm` before matching, as whole words.

A wording is caught when its prompt copy is:
- the wording itself, or one of its parts between list separators (| : ; , ( ) or a spaced dash), of
  two words or more ("Strong Appetite", "Target classes | High risk" -> "target classes"); or
- any run of three words or more taken from inside it.
Single words are generic ("Yes", "Preferred") and allowed. A run of exactly two words taken from inside
a longer wording is not checked: "of the" and "such as" are English, not a carrier's format (measured
2026-12-14: every such hit in the current prompts was one of those, or a generic line name).
"""

import csv
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.chunking.vision import norm

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = sorted((ROOT / "core" / "chunking" / "prompts").glob("*"))
REPLIES = sorted((ROOT / "tests" / "fixtures" / "reader_replies").glob("*.json"))
CARRIERS = ROOT / "seeds" / "carriers.csv"
# the carrier level words that used to be a seed (ADR 0027), kept as a deny-list only (ADR 0056)
LEVEL_WORDS = ROOT / "tests" / "fixtures" / "carrier_level_words.csv"

# A generic line-of-business name the v3/v4 prompts give as an example line; one recorded reply also
# prints it as a heading. A name every carrier uses, not one carrier's format. Never a level word.
GENERIC = frozenset({"professional liability"})
_SEPARATORS = re.compile(r"[|:;,()]|\s[-–—]\s")


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def carrier_names() -> set[str]:
    rows = _csv(CARRIERS)
    names = {r["name"] for r in rows} | {a for r in rows for a in r["aliases"].split(";") if a}
    names |= {r["carrier"] for r in _csv(LEVEL_WORDS)}
    names |= {json.loads(p.read_text(encoding="utf-8")).get("carrier") or "" for p in REPLIES}
    return {n for n in map(norm, names) if n}


def _reply_wordings(reply: dict) -> Iterator[str]:
    for page in reply["pages"].values():
        sections = (page.get("sections") or {}).get("reading") or {}
        for s in sections.get("sections", []):
            yield from (w for w in (s.get("heading"), s.get("line_of_business")) if w)
        legend = (page.get("legend") or {}).get("reading") or {}
        yield from (e["wording"] for e in legend.get("legend", []))


def printed_wordings() -> set[str]:
    words = {r["word"] for r in _csv(LEVEL_WORDS)}
    for p in REPLIES:
        words |= set(_reply_wordings(json.loads(p.read_text(encoding="utf-8"))))
    return words


def banned_phrases(wordings: set[str]) -> set[str]:
    """Normalised phrases that must not appear in a prompt (the rules in the module docstring)."""
    out: set[str] = set()
    for w in wordings:
        for part in [w, *_SEPARATORS.split(w)]:
            if len(norm(part).split()) >= 2:
                out.add(norm(part))
        ws = norm(w).split()
        out |= {
            " ".join(ws[i : i + n]) for n in range(3, len(ws) + 1) for i in range(len(ws) - n + 1)
        }
    return out - GENERIC


NAMES = carrier_names()
BANNED = banned_phrases(printed_wordings())


def offending(text: str) -> list[str]:
    padded = f" {norm(text)} "
    return sorted(p for p in NAMES | BANNED if f" {p} " in padded)


def test_the_sources_are_read() -> None:
    """A guard that reads nothing passes everything: each source must give what it is known to hold."""
    assert PROMPTS and REPLIES
    assert {"chubb", "the hartford", "phly", "qbe north america"} <= NAMES
    assert "strong appetite" in BANNED
    assert "auto general liability property umbrella workers comp" in BANNED
    assert "single entities" in BANNED  # a part between separators of a recorded lob wording


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.name)
def test_a_prompt_names_no_carrier_and_copies_no_printed_wording(prompt: Path) -> None:
    assert offending(prompt.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "text",
    [
        "Read the page as CHUBB prints it.",  # a carrier name, any case
        "e.g. a cell marked by Philadelphia Insurance Companies",
        "a mark such as PHLY's tick",  # an alias
        "Example legend: Strong Appetite",  # a level word
        "Offer our total account solution to all of these business classes",  # carrier-keyed sentence
        "a heading like Auto General Liability Property Umbrella Workers' Comp",  # a fixture lob
        "Single Entities",  # a part of a fixture wording
        "coverage for qualified self-insureds",  # a three-word run inside a fixture wording
    ],
)
def test_the_guard_bites_on_a_carrier_name_or_a_printed_wording(text: str) -> None:
    assert offending(text)


@pytest.mark.parametrize(
    "text",
    [
        "Yes, No, Covered, Preferred, Refer to Underwriter, * and T are marks.",
        "Chubbs and Travelersville are not carrier names.",  # whole words only
        "for example Professional Liability or General Liability",  # generic line names
        "a column of the table, such as the first",
    ],
)
def test_generic_wording_passes(text: str) -> None:
    assert offending(text) == []


def test_no_level_word_is_ever_exempt() -> None:
    """The exemption is for a generic line name only: a carrier-keyed level wording never is."""
    assert not GENERIC & {norm(r["word"]) for r in _csv(LEVEL_WORDS)}
