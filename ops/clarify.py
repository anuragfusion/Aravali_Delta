"""Test only: what the test assistant asks back, decided by code from the reading and the database.

One question per turn. It stops the answer only when the answer would be about the wrong place;
otherwise the answer goes ahead under the question. Options are only names the database holds,
copied as printed: the model never writes one."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ops.answer_check import closest_per_carrier, match_classes
from ops.answer_lab import Asked, Reference

BROAD = 20  # class names one phrase matches: restaurant 77, contractor 25, dental 11, roofing 7 (2026-12-22)
EXAMPLES = 5


@dataclass(frozen=True)
class Clarify:
    text: str
    options: tuple[str, ...] = ()
    stops: bool = False


def places_named(
    said: str, places: Mapping[str, str], carriers: Iterable[str], codes: bool = True
) -> dict[str, str]:
    """Pure. The places (name -> code) a person's own words name. Carrier names go first ("Texas
    Mutual" is a carrier, not Texas); a code counts only in capitals ("OK", never "ok")."""
    for name in sorted(carriers, key=len, reverse=True):
        said = re.sub(rf"\b{re.escape(name)}\b", " ", said, flags=re.I)
    # ponytail: words only, no city list; a city is caught as an inferred state instead
    return {
        n: code
        for n, code in places.items()
        if re.search(rf"\b{re.escape(n)}\b", said, re.I)
        or (codes and re.search(rf"\b{re.escape(code.split('-')[-1])}\b", said))
    }


def inferred_states(
    states: Iterable[str], said: str, places: Mapping[str, str], carriers: Iterable[str]
) -> tuple[str, ...]:
    """Pure. States read that the person's words (this question and the earlier ones) never name:
    read from a city ("Dallas") or guessed. The page shows them; they are never silent."""
    named = set(places_named(said, places, carriers).values())
    return tuple(s for s in states if s not in named)


def what_to_ask(asked: Asked, now: str, ref: Reference) -> Clarify | None:
    """Pure. The one thing to ask this turn, or None. `now` is this question's own words only: a
    place named earlier must not stop a follow-up. A place named but lost by the reading stops the
    answer, which would otherwise be about the agency's licensed states (Puerto Rico, 2026-12-22)."""
    if asked.intent == "outside":
        return None
    names = (*ref.carriers, *([asked.unknown_carrier] if asked.unknown_carrier else []))
    named = places_named(now, ref.place_codes, names, codes=False)  # "ON", "IN", "OR" are words too
    if missed := [n for n, code in named.items() if code not in asked.states]:
        text = f"Your question names {', '.join(missed)}, but it was not read for it, so nothing was searched."
        return Clarify(text, tuple(f"Same question for {n}" for n in missed), stops=True)
    return _broad(asked, ref)


def _broad(asked: Asked, ref: Reference) -> Clarify | None:
    """A business whose class names run past BROAD: offer each carrier's nearest, as printed."""
    who = ref.carriers.get(asked.carrier or "")
    labels = [x for x in ref.labels if who in (None, x[0])]
    every = match_classes(asked.phrases, [n for _, n in labels], None)
    if len(every) <= BROAD:
        return None
    nearest = match_classes(asked.phrases, closest_per_carrier(asked.phrases, labels, 1), EXAMPLES)
    text = (
        f'"{asked.phrases[0]}" matches {len(every)} business classes in our guides. Which is '
        "closest? The answer below goes ahead without it."
    )
    return Clarify(text, tuple(nearest))
