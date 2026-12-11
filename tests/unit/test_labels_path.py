from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.conftest import build_settings

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def test_labels_path_inside_the_repo_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELS_PATH", str(ROOT / "tests" / "labels.md"))
    with pytest.raises(ValidationError, match="outside the repository"):
        build_settings()
    monkeypatch.setenv("LABELS_PATH", str(ROOT / "tests" / ".." / "labels.md"))
    with pytest.raises(ValidationError, match="outside the repository"):
        build_settings()


def test_labels_path_outside_the_repo_is_accepted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "labels.md"
    monkeypatch.setenv("LABELS_PATH", str(target))
    assert build_settings().labels_path == target.resolve()


def test_labels_path_has_no_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LABELS_PATH", raising=False)
    s = build_settings()
    assert s.labels_path is None
    others = [v for k, v in s.model_dump().items() if k != "labels_path"]
    assert not any("labels" in str(v).lower() for v in others)


def test_labels_path_expands_the_home_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LABELS_PATH", "~/labels.md")
    assert build_settings().labels_path == (tmp_path / "labels.md").resolve()
    # the check runs on the expanded path: a home inside the repo is refused
    monkeypatch.setenv("HOME", str(ROOT / "tests"))
    with pytest.raises(ValidationError, match="outside the repository"):
        build_settings()


def test_core_never_reads_labels_path() -> None:
    allowed = ROOT / "core" / "config" / "settings.py"
    hits = [
        str(f)
        for top in ("core", "api", "worker")
        for f in (ROOT / top).rglob("*.py")
        if f != allowed and ("labels_path" in f.read_text() or "LABELS_PATH" in f.read_text())
    ]
    assert hits == []
