"""Prose is split by size with overlap, breaking on paragraph ends first. An underwriting rule is
NEVER split by size: a rule cut in half is two rules that each say less than the original."""

from collections.abc import Sequence

from core.chunking.tokens import TOKENS_PER_WORD, count_tokens


def split_prose(paragraphs: Sequence[str], max_tokens: int = 512, overlap: int = 64) -> list[str]:
    """Pack whole paragraphs up to `max_tokens`; a paragraph longer than that is cut on words.
    Every chunk after the first begins with the last `overlap` tokens of the one before it."""
    pieces: list[str] = []
    for para in paragraphs:
        pieces += _cut(para, max_tokens) if count_tokens(para) > max_tokens else [para]
    packed: list[str] = []
    cur: list[str] = []
    for piece in pieces:
        if cur and count_tokens(" ".join([*cur, piece])) > max_tokens:
            packed.append("\n".join(cur))
            cur = []
        cur.append(piece)
    if cur:
        packed.append("\n".join(cur))
    return (
        [
            packed[0],
            *(f"{_tail(a, overlap)}\n{b}" for a, b in zip(packed, packed[1:], strict=False)),
        ]
        if packed
        else []
    )


def _cut(text: str, max_tokens: int) -> list[str]:
    words = text.split()
    step = max(1, int(max_tokens / TOKENS_PER_WORD) - 1)
    return [" ".join(words[i : i + step]) for i in range(0, len(words), step)]


def _tail(text: str, overlap: int) -> str:
    """The last words of `text` worth about `overlap` tokens."""
    keep = max(1, int(overlap / TOKENS_PER_WORD))
    return " ".join(text.split()[-keep:])


def rule_chunks(rules: Sequence[str]) -> list[str]:
    """One chunk per rule, whatever its length."""
    return [r.strip() for r in rules if r.strip()]
