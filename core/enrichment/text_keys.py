"""Text keys for the tables reader (ADR 0058 D2): a legend entry whose printed mark is short text
("Y=Yes", "N: No", or several in one run "Key: Y=Yes N=No") printed right before its wording on the
page. Measured on the page, never taken from the model's mark string alone. Split from table_cells
(400-line cap); table_cells re-exports every public name."""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from core.chunking.label_beside import label_after, plain_words
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.sections_rows import text_forms
from core.models.blocks import Page, Word

# why a legend wording has no text key (TextKeys.refused)
MARK_NOT_TEXT = "mark_not_text"  # no mark, or a hint the page does not print
NO_TOKEN = "no_token_before_wording"
TOKENS_DISAGREE = "tokens_disagree"
SAME_TOKEN = "same_token_two_wordings"
KEY_REASONS = (MARK_NOT_TEXT, NO_TOKEN, TOKENS_DISAGREE, SAME_TOKEN)

_SEP = "=:-–—"
_INLINE = re.compile(
    r"^(\S+?)(?:\s*[=:–—]\s*|\s+-\s*|-\s+|\s+)(\S.*)$"
)  # "Y=Yes", "Y - Yes", "Y- Yes", "Y Yes"


@dataclass(frozen=True)
class TextKeys:
    keys: Mapping[str, str] = field(
        default_factory=dict
    )  # normalised printed text -> legend wording
    refused: Mapping[str, str] = field(default_factory=dict)  # wording -> why it has no text key


def _tok(text: str) -> str:
    """A printed token as compared: NFKC, case-folded, spaces collapsed; symbols kept ("✓", "n/a")."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _forms(text: str) -> frozenset[str]:
    return frozenset(f for f in text_forms(text) if f.strip())


def _pairs(words: list[Word], w: Word) -> list[tuple[str, str]]:
    """(token, label) readings of a run: split at its separator, or the run as the token and the
    label printed beside it (a lone separator word in between is dropped)."""
    text = w.text.strip()
    out = [(m[1], m[2])] if (m := _INLINE.match(text)) else []
    tok = text.rstrip(_SEP).strip()
    if tok and (lab := label_after(words, w.box)):
        out.append((tok, lab[0].lstrip(_SEP + " ")))
    return out


def _printed(page: Page | None, c: LegendCandidate) -> set[str]:
    """The candidate's mark, when its page prints it right before the wording."""
    if page is None:
        return set()
    mark, want, words = _tok(c.mark or ""), _forms(c.wording), plain_words(page)
    hits = (
        _tok(t) == mark and bool(_forms(lab) & want) for w in words for t, lab in _pairs(words, w)
    )
    inside = re.compile(
        rf"(?:^|\s){re.escape(mark)}\s*[=:–—]\s*{re.escape(_tok(c.wording))}(?:$|\s)"
    )
    in_run = (inside.search(_tok(w.text)) for w in words)  # "Key: Y=Yes N=No" printed as one run
    return {mark} if any(hits) or any(in_run) else set()


def _shared(single: Mapping[str, str], refused: dict[str, str]) -> dict[str, str]:
    owners: dict[str, set[frozenset[str]]] = {}
    for wd, tok in single.items():
        owners.setdefault(tok, set()).add(_forms(wd))
    keys: dict[str, str] = {}
    for wd, tok in single.items():
        if len(owners[tok]) > 1:
            refused[wd] = SAME_TOKEN
        else:
            keys[tok] = wd
    return keys


def text_keys(pages: Sequence[Page], legend: Sequence[LegendCandidate]) -> TextKeys:
    by_no = {p.number: p for p in pages}
    found: dict[str, set[str]] = {}
    hinted: set[str] = set()
    for c in legend:
        if c.kind != "legend":
            continue
        if c.mark is None or not _tok(c.mark):
            hinted.add(c.wording)
            continue
        printed = _printed(by_no.get(c.page), c)
        if c.mark_is_hint and not printed:  # a hint counts only when this page prints it as a key
            hinted.add(c.wording)
            continue
        found.setdefault(c.wording, set()).update(printed)
    refused = {wd: MARK_NOT_TEXT for wd in hinted - found.keys()}
    for wd, toks in found.items():
        if len(toks) != 1:
            refused[wd] = TOKENS_DISAGREE if toks else NO_TOKEN
    single = {wd: next(iter(t)) for wd, t in found.items() if len(t) == 1}
    keys = _shared(single, refused)
    return TextKeys(keys, refused)
