"""The fact check's pure parts: loading, where a quote is printed, how it was stored, and what changed
between two runs. Neutral sentences; nothing is read from a database, a store or a real guide."""

import json

import pytest

from ops.fact_check import (
    Fact,
    compare,
    fact_id,
    file_key,
    load_facts,
    quote_found,
    status,
    summary_rows,
)

pytestmark = pytest.mark.unit
QUOTE = "The alpha limit is $5,000 per beta."


def fact(**kw: object) -> Fact:
    base: dict[str, object] = dict(carrier="Carrier A", file="guide.pdf", page=1, area="limits",
                                   fact="alpha limit", quote=QUOTE, visual=False, reviewed=False)  # fmt: skip
    return Fact(**{**base, **kw})  # type: ignore[arg-type]


def test_facts_load_from_jsonl_and_are_unreviewed_unless_marked(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "facts.jsonl"
    rows = [{"carrier": "Carrier A", "file": "g.pdf", "page": 2, "area": "a", "fact": "f",
             "quote": QUOTE, "visual": False, "agent_status_c3": "intact"}]  # fmt: skip
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n\n")
    [f] = load_facts(p)
    assert f.page == 2 and f.reviewed is False and f.quote == QUOTE


def test_a_fact_id_is_stable_and_depends_on_file_page_and_quote() -> None:
    assert fact_id(fact()) == fact_id(fact(area="other"))
    assert fact_id(fact()) != fact_id(fact(page=2)) and len(fact_id(fact())) == 12


def test_file_names_match_however_the_url_escapes_them() -> None:
    assert file_key("Binding%20-%20Day%202.pdf") == file_key("Binding_20-_20Day_202.pdf")


def test_a_quote_is_found_on_its_page_elsewhere_in_the_document_or_not_at_all() -> None:
    assert quote_found(QUOTE, "x The alpha limit is $5,000 per beta. y", "") == "page"
    assert quote_found(QUOTE, "nothing here", "the alpha limit is 5,000 per beta") == "document"
    assert quote_found(QUOTE, "nothing here", "nothing there either") == "no"


def test_a_quote_inside_one_chunk_is_intact_whatever_the_punctuation() -> None:
    assert status(QUOTE, ["Intro. The alpha limit is $5000 - per beta! More."]) == "intact"


def test_every_word_in_one_chunk_but_interleaved_is_garbled() -> None:
    merged = "The alpha limit gamma delta is $5,000 epsilon per beta."
    assert status(QUOTE, [merged]) == "garbled"


def test_words_spread_over_two_chunks_are_split() -> None:
    assert status(QUOTE, ["The alpha limit is", "5,000 per beta"]) == "split"


def test_a_word_in_no_chunk_is_missing() -> None:
    assert status(QUOTE, ["The alpha limit is 5,000"]) == "missing"
    assert status("", ["anything"]) == "missing"


def test_compare_lists_facts_that_got_worse_and_better() -> None:
    old = {"a": "intact", "b": "garbled", "c": "missing", "d": "intact"}
    new = {"a": "garbled", "b": "intact", "c": "missing", "e": "intact"}
    assert compare(old, new) == {"worse": ["a"], "better": ["b"], "gone": ["d"], "added": ["e"]}


def test_summary_rows_count_statuses_per_document() -> None:
    results = [
        {"carrier": "A", "file": "g.pdf", "status": "intact", "quote_found": "page", "visual": False, "reviewed": False},
        {"carrier": "A", "file": "g.pdf", "status": "missing", "quote_found": "no", "visual": True, "reviewed": True},
    ]  # fmt: skip
    [row] = summary_rows(results)
    assert row["facts"] == 2 and row["intact"] == 1 and row["missing"] == 1
    assert row["quote_not_in_pdf"] == 1 and row["visual"] == 1 and row["reviewed"] == 1
