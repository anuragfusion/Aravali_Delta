from datetime import date
from pathlib import Path

from seeds.class_codes import FILES, all_class_codes, load_class_codes

HEAD = "code,title,system_version,source,source_url,fetched_at\n"


def test_a_blank_system_version_is_null_not_an_empty_string(tmp_path: Path) -> None:
    f = tmp_path / "x.csv"
    f.write_text(HEAD + "0100,Crops,,sec_sic,https://example.test,2026-10-27\n")
    (row,) = load_class_codes(f, "SIC")
    assert row["system_version"] is None
    assert row["fetched_at"] == date(2026, 10, 27)
    assert row["system"] == "SIC" and row["description"] == "Crops"


def test_the_seed_files_are_whole_and_every_row_names_its_source() -> None:
    rows = all_class_codes()
    assert {p.name for p in FILES.values()} == {"naics_2022.csv", "sic.csv"}
    by = {s: [r for r in rows if r["system"] == s] for s in FILES}
    assert len(by["NAICS"]) == 2125 and len(by["SIC"]) == 444
    assert all(r["source"] and r["source_url"] for r in rows)
    assert {r["system_version"] for r in by["NAICS"]} == {"2022"}
    assert {r["system_version"] for r in by["SIC"]} == {None}  # VERIFY: edition not stated


def test_no_code_repeats_inside_a_system() -> None:
    rows = all_class_codes()
    assert len({(r["system"], r["code"]) for r in rows}) == len(rows)
