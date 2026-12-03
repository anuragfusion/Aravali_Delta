"""Token estimate for chunk sizing.

# ponytail: a word-based estimate with a safety margin, not a tokenizer. The 512 / 64 sizes are
# tunables (docs/verify.md), and the target models' tokenizers differ, so an exact count would be
# false precision. Swap in a real tokenizer if a model's context limit ever bites.
"""

import re

_WORD = re.compile(r"\S+")
TOKENS_PER_WORD = 1.3


def count_tokens(text: str) -> int:
    return int(len(_WORD.findall(text)) * TOKENS_PER_WORD) + (1 if text.strip() else 0)
