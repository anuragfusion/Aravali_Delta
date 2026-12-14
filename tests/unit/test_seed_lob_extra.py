import csv
from pathlib import Path

from core.enrichment.wording import LOB_NAMES

EXTRA = Path(__file__).parents[2] / "seeds" / "lines_of_business_extra.csv"


def _rows() -> list[dict[str, str]]:
    with EXTRA.open(newline="") as f:
        return list(csv.DictReader(f))


def test_the_extra_lines_never_collide_with_the_named_lines() -> None:
    codes = [r["code"] for r in _rows()]
    assert len(codes) == len(set(codes)) == 22
    assert not set(codes) & set(LOB_NAMES)


def test_the_extra_lines_stay_out_of_note_scope() -> None:
    """note_scope matches every LOB_NAMES code and name in a note to decide a row's scope. A line added
    there changes how ingested notes are scoped, so it needs its own gated change, not a seed."""
    names = {r["name"].lower() for r in _rows()}
    assert not names & {n.lower() for n in LOB_NAMES.values()}


def test_a_code_is_capitals_and_every_line_names_its_dump_source() -> None:
    for r in _rows():
        assert r["code"].isalpha() and r["code"].isupper()
        assert r["name"].strip() and r["dump_lob_id"].strip()
