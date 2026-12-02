from pathlib import Path

import pytest

from ops.checks.size import check_file, main

pytestmark = pytest.mark.unit


def test_file_over_400_lines_is_flagged(tmp_path: Path) -> None:
    f = tmp_path / "big.py"
    f.write_text("x = 1\n" * 401)
    assert any("401 lines" in p for p in check_file(f))


def test_file_of_exactly_400_lines_passes(tmp_path: Path) -> None:
    f = tmp_path / "ok.py"
    f.write_text("x = 1\n" * 400)
    assert check_file(f) == []


def test_function_over_50_lines_is_flagged(tmp_path: Path) -> None:
    f = tmp_path / "long_fn.py"
    f.write_text("def long_one():\n" + "    x = 1\n" * 50)  # 51 lines including the def
    assert any("long_one() is 51 lines" in p for p in check_file(f))


def test_async_function_over_50_lines_is_flagged(tmp_path: Path) -> None:
    f = tmp_path / "long_async.py"
    f.write_text("async def long_one():\n" + "    x = 1\n" * 50)
    assert check_file(f)


def test_function_of_50_lines_passes(tmp_path: Path) -> None:
    f = tmp_path / "fn.py"
    f.write_text("def fine():\n" + "    x = 1\n" * 49)
    assert check_file(f) == []


def test_this_repository_is_clean() -> None:
    assert main(str(Path(__file__).resolve().parents[2])) == 0
