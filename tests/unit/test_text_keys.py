"""Text keys for the tables reader (ADR 0058 D2), moved from test_table_cells (400-line cap).

Synthetic geometry and fictitious wordings ("Yes", "Not here"); nothing here is a claim about any
carrier's document.
"""

import pytest

from core.enrichment.table_cells import (
    MARK_NOT_TEXT,
    NO_TOKEN,
    SAME_TOKEN,
    TOKENS_DISAGREE,
    text_keys,
)
from tests.unit.pdf_builders import word
from tests.unit.test_table_cells import TEXT_KEY_WORDS, YN, _legend, _page

pytestmark = pytest.mark.unit


# --- text keys -----------------------------------------------------------------------------------


def test_text_key_printed_with_equals_or_colon_is_a_key() -> None:
    got = text_keys([_page(*TEXT_KEY_WORDS)], YN)
    assert dict(got.keys) == {"y": "Yes", "n": "No"} and not got.refused
    split = [word("Y", 40, 300, 6.0), word("=", 48, 300, 6.0), word("Yes", 56, 300, 20.0)]
    assert dict(text_keys([_page(*split)], YN[:1]).keys) == {"y": "Yes"}


def test_text_key_whose_token_is_not_printed_before_the_wording_is_refused() -> None:
    """The model's mark alone never makes a key: "D" is not printed before "Decline" (a word "Target"
    is), and a wording printed alone has no token."""
    page = _page(word("Target", 40, 300, 30.0), word("Decline", 74, 300, 30.0),
                 word("Maybe", 40, 340, 30.0))  # fmt: skip
    got = text_keys([page], [_legend("D", "Decline"), _legend("M", "Maybe")])
    assert not got.keys
    assert dict(got.refused) == {"Decline": NO_TOKEN, "Maybe": NO_TOKEN}


def test_a_hint_mark_is_not_a_text_key() -> None:
    got = text_keys([_page(*TEXT_KEY_WORDS)], [_legend("green square", "Yes", hint=True)])
    assert not got.keys and dict(got.refused) == {"Yes": MARK_NOT_TEXT}


def test_a_mark_flagged_as_a_hint_is_a_text_key_when_the_page_prints_it_before_the_wording() -> (
    None
):
    # the legend check splits on spaces, so "Y=Yes" printed as one run flags the mark "Y" as a hint;
    # this module's own printed check is the proof (T5, 2026-12-16)
    got = text_keys([_page(*TEXT_KEY_WORDS)], [_legend("Y", "Yes", hint=True)])
    assert dict(got.keys) == {"y": "Yes"} and not got.refused


def test_several_keys_printed_in_one_run_are_each_a_text_key() -> None:
    page = _page(word("Key: Y=Yes N=No N/A=Not here", 40, 300, 160.0))
    legend = [_legend("Y", "Yes"), _legend("N", "No"), _legend("N/A", "Not here")]
    got = text_keys([page], legend)
    assert dict(got.keys) == {"y": "Yes", "n": "No", "n/a": "Not here"} and not got.refused


def test_a_key_inside_a_run_needs_a_separator() -> None:
    """Inside a longer run only "token=wording" counts: "No Y Yes" is prose, not a key."""
    page = _page(word("Key: Y Yes", 40, 300, 80.0))
    got = text_keys([page], [_legend("Y", "Yes")])
    assert not got.keys and dict(got.refused) == {"Yes": NO_TOKEN}


def test_one_token_for_two_wordings_is_refused() -> None:
    page = _page(word("Y=Yes", 40, 300, 40.0), word("Y = Always", 40, 340, 50.0))
    got = text_keys([page], [_legend("Y", "Yes"), _legend("Y", "Always")])
    assert not got.keys
    assert dict(got.refused) == {"Yes": SAME_TOKEN, "Always": SAME_TOKEN}


def test_one_wording_with_two_tokens_is_refused() -> None:
    page = _page(word("Y=Yes", 40, 300, 40.0), word("X=Yes", 40, 340, 40.0))
    got = text_keys([page], [_legend("Y", "Yes"), _legend("X", "Yes")])
    assert not got.keys and dict(got.refused) == {"Yes": TOKENS_DISAGREE}


def test_a_dash_then_a_space_after_the_token_is_a_separator() -> None:
    """ "✓- Yes": the dash follows the token directly and a space follows the dash."""
    page = _page(word("✓- Yes", 40, 300, 40.0))
    got = text_keys([page], [_legend("✓", "Yes")])
    assert dict(got.keys) == {"✓": "Yes"} and not got.refused


def test_a_hyphen_inside_a_word_is_not_a_separator() -> None:
    """ "Y-Yes" with no space after the hyphen is one hyphenated word, not a key."""
    page = _page(word("Y-Yes", 40, 300, 40.0))
    got = text_keys([page], [_legend("Y", "Yes")])
    assert not got.keys and dict(got.refused) == {"Yes": NO_TOKEN}
