"""How a returned chunk meets the asked states (ADR 0055, accepted by the owner 2026-12-14). Pure.

- `stated`: its territory (its own, or its guide's) includes an asked state: a match.
- `excluded`: its own text names an asked state as an exception ("not available in NY"). It is returned
  for that state because it is about that state; it NEVER means the chunk applies there.
- `not_in_exclusion_list`: its own text lists exclusions, none of them an asked state (owner's rule 2).
  Apart, with the chunks that state nothing; never read as included.
- `unstated`: it states nothing about states (ADR 0052).
- None: no state was asked.

Only what the text states is read (owner's rule 1) and nothing is inferred between states (rule 5): an
exclusion line is the chunk's own, and is not spread to the rest of its guide.
"""

from collections.abc import Sequence

from core.models.search import JURISDICTION_BLIND_MODES


def jurisdiction_match(
    mode: str, jurisdictions: Sequence[str], exclusions: Sequence[str], asked: Sequence[str]
) -> str | None:
    if not asked:
        return None
    want = set(asked)
    if mode not in JURISDICTION_BLIND_MODES and want & set(jurisdictions):
        return (
            "stated"  # a blind mode never reads as stated, whatever its array holds (invariant 2)
        )
    if want & set(exclusions):
        return "excluded"
    if exclusions:
        return "not_in_exclusion_list"
    return "unstated"
