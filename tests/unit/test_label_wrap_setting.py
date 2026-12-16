"""LABEL_WRAP reaches Settings through the environment, and compose passes it (ADR 0055 addendum
2026-12-16). Off unless the owner sets it: the code default stays None (test_settings)."""

from pathlib import Path

import pytest

from core.config.settings import WrapGeometry
from tests.conftest import build_settings

pytestmark = pytest.mark.unit
COMPOSE = Path(__file__).parents[2] / "ops" / "compose.yml"


def test_label_wrap_unset_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LABEL_WRAP", raising=False)
    assert build_settings().label_wrap is None


def test_label_wrap_null_is_off_the_value_compose_passes_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LABEL_WRAP", "null")
    assert build_settings().label_wrap is None


def test_label_wrap_empty_object_is_on_with_the_default_geometry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LABEL_WRAP", "{}")
    assert build_settings().label_wrap == WrapGeometry()


def test_compose_passes_label_wrap_off_by_default() -> None:
    """Without this line the setting can never reach a container, whatever the owner puts in .env."""
    assert "LABEL_WRAP: ${LABEL_WRAP:-null}" in COMPOSE.read_text()
