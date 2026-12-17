import csv

from seeds.run import LOB_EXTRA, LOBS, lob_rows


def _rows() -> list[dict[str, str]]:
    with LOB_EXTRA.open(newline="") as f:
        return list(csv.DictReader(f))


def test_the_extra_lines_never_collide_with_the_named_lines() -> None:
    codes = [r["code"] for r in _rows()]
    assert len(codes) == len(set(codes)) == 22
    assert not set(codes) & {r["code"] for r in lob_rows(LOBS)}


def test_the_extra_lines_never_repeat_a_confirmed_lines_name() -> None:
    """The confirmed lines (ADR 0027) and the unconfirmed extra ones stay apart: an extra line never
    reuses a confirmed name, so the two are never mistaken for each other. (The note_scope reason for
    this test went with note_scope, ADR 0056.)"""
    names = {r["name"].lower() for r in _rows()}
    assert not names & {r["name"].lower() for r in lob_rows(LOBS)}


def test_a_code_is_capitals_and_every_line_names_its_dump_source() -> None:
    for r in _rows():
        assert r["code"].isalpha() and r["code"].isupper()
        assert r["name"].strip() and r["dump_lob_id"].strip()


def test_the_confirmed_lines_are_the_thirteen_of_adr_0027() -> None:
    codes = [r["code"] for r in lob_rows(LOBS)]
    assert len(codes) == len(set(codes)) == 13 and "BOP" in codes and "CRIME" in codes
