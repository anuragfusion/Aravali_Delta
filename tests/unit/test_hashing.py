"""Hashes and normalisation. Synthetic text only; no appetite content."""

from core.hashing.hashes import chunk_hash, content_hash, raw_hash
from core.hashing.normalise import normalise


def test_identical_input_gives_identical_hashes() -> None:
    assert raw_hash(b"abc") == raw_hash(b"abc")
    assert chunk_hash("text", "a > b") == chunk_hash("text", "a > b")
    assert raw_hash(b"abc") != raw_hash(b"abd")


def test_the_separator_makes_the_split_unambiguous() -> None:
    assert chunk_hash("ab", "c") != chunk_hash("a", "bc")


def test_a_cosmetic_banner_or_date_change_leaves_the_content_hash_alone() -> None:
    a = "Banner one\nBody line\nPrinted on 2026-01-01\nPage 1 of 3"
    b = "Banner two\nBody line\nPrinted on 2026-02-09\nPage 2 of 3"
    boiler = frozenset({"banner one", "banner two"})
    assert content_hash(normalise(a, boilerplate=boiler)) == content_hash(
        normalise(b, boilerplate=boiler)
    )


def test_a_real_body_change_changes_the_content_hash() -> None:
    assert content_hash(normalise("Body one")) != content_hash(normalise("Body two"))


def test_session_ids_in_urls_are_dropped() -> None:
    assert normalise("see https://x.test/a?sid=123&q=1") == normalise(
        "see https://x.test/a?sid=999&q=1"
    )


def test_whitespace_collapses_and_order_is_preserved() -> None:
    assert normalise("b   c\n\n\n\na") == "b c\na"


def test_a_number_alone_on_a_line_is_content_not_a_page_number() -> None:
    """A changed limit or code must change the content hash, or Gate 2 loses the edit silently."""
    a = "Revenue limit\n5000000\nClass\n238160"
    b = "Revenue limit\n10000000\nClass\n999999"
    assert "5000000" in normalise(a) and "238160" in normalise(a)
    assert content_hash(normalise(a)) != content_hash(normalise(b))


def test_explicit_page_markers_are_still_dropped() -> None:
    body = "Body line"
    for marker in ("Page 3", "page 3 of 12", "- 3 -", "-3-"):
        assert normalise(f"{body}\n{marker}") == body


def test_a_bare_year_or_code_line_survives() -> None:
    assert normalise("Effective\n2025\nroofing") == "Effective\n2025\nroofing"
