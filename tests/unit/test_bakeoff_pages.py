"""Which pages the bake-off reads, and how a stopped run resumes without paying twice. Synthetic
manifests only: carrier names here are obviously fictitious."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from ops.bakeoff_pages import PageRef, call_key, load_done, load_manifest, sample_pages

pytestmark = pytest.mark.unit


def refs() -> list[PageRef]:
    return [
        PageRef(c, f"{c}-{d}.pdf", f"sha-{c}-{d}", n, 1000, 612.0, 792.0)
        for c, docs in (("carrier-A", 2), ("carrier-B", 1), ("carrier-C", 3))
        for d in range(docs)
        for n in range(1, 5)
    ]


def test_a_sample_covers_every_carrier_before_it_takes_a_second_page_of_any() -> None:
    got = sample_pages(refs(), 3)
    assert {r.carrier for r in got} == {"carrier-A", "carrier-B", "carrier-C"}


def test_a_sample_is_the_same_every_time_and_has_no_page_twice() -> None:
    a, b = sample_pages(refs(), 7), sample_pages(refs(), 7)
    assert a == b and len({(r.sha, r.page) for r in a}) == 7


def test_a_required_page_comes_first_and_is_not_repeated() -> None:
    want = ("carrier-C-2.pdf", 3)
    got = sample_pages(refs(), 5, must=[want])
    assert (got[0].file, got[0].page) == want and sum((r.file, r.page) == want for r in got) == 1


def test_a_required_page_that_is_not_in_the_corpus_is_an_error_not_a_silent_skip() -> None:
    with pytest.raises(LookupError):
        sample_pages(refs(), 3, must=[("nowhere.pdf", 1)])


def test_a_call_has_one_key_per_model_variant_page_and_repeat() -> None:
    r = refs()[0]
    keys = {
        call_key(m, v, r, n) for m in ("m1", "m2") for v in ("image", "text+image") for n in (1, 2)
    }
    assert len(keys) == 8


def test_resume_reads_what_was_done_and_what_it_cost(tmp_path: Path) -> None:
    r = refs()[0]
    rec = {
        "model": "m1",
        "variant": "image",
        "sha": r.sha,
        "page": r.page,
        "repeat": 1,
        "cost_usd": 0.25,
    }
    f = tmp_path / "calls.jsonl"
    f.write_text(json.dumps(rec) + "\n" + json.dumps(rec | {"model": "m2", "cost_usd": 0.5}) + "\n")
    done, spent = load_done(f)
    assert call_key("m1", "image", r, 1) in done and call_key("m2", "image", r, 1) in done
    assert spent == Decimal("0.75")  # the budget is for the whole study, not for one sitting


def test_resume_of_a_missing_file_is_nothing_done_and_nothing_spent(tmp_path: Path) -> None:
    assert load_done(tmp_path / "none.jsonl") == (set(), Decimal(0))


def test_the_manifest_is_read_back_as_page_refs(tmp_path: Path) -> None:
    m = [{"carrier": "carrier-A", "file": "a.pdf", "sha": "s1", "pdf": "s1.pdf",
          "pages": [{"n": 1, "chars": 10, "w": 612.0, "h": 792.0}]}]  # fmt: skip
    (tmp_path / "manifest.json").write_text(json.dumps(m))
    assert load_manifest(tmp_path) == [PageRef("carrier-A", "a.pdf", "s1", 1, 10, 612.0, 792.0)]
