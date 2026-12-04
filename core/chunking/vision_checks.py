"""Code checks on a model's reading of a page, beyond "the label is on the page" (docs/verify.md).

A model can put a real label in the wrong role: a segment ("Professional Services") as the row, or a
meaning it made up out of words that happen to appear in a footer. Both pass a words-are-on-the-page
check, so each gets its own."""

from collections import Counter
from collections.abc import Iterable


def repeated_labels(normalised: Iterable[str]) -> list[str]:
    """Row labels (already normalised) that appear more than once in one table. A class has one row;
    a repeated label means the model used a heading that spans many rows, which would silently widen
    one class's appetite to a whole segment."""
    return sorted(label for label, n in Counter(normalised).items() if n > 1)
