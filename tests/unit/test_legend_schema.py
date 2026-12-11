"""Legend reader schema (ADR 0038 addendum f). The model copies marks and printed wording; it never
names a level, a status, a class, a tenant, an authority, a scope or a state (invariant 12)."""

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.chunking.legend_schema import PROMPT_VERSION, SYSTEM, LegendReading

pytestmark = pytest.mark.unit
ENTRY = {"mark": "*", "wording": "status-1", "evidence": "* = status-1"}
PROMPT = Path("core/chunking/prompts/legend-v1.txt")
PROMPT_SHA256 = "d10fb0d1326780fa015a6f1080cf26dbc67e88ee07639f7889dccabc3cda554e"
BANNED = [
    "suggested_level",
    "level",
    "status",
    "class",
    "tenant",
    "authority",
    "scope",
    "state",
    "LOB",
]


@pytest.mark.parametrize("key", BANNED)
def test_a_model_cannot_name_a_level_status_class_tenant_authority_scope_or_state_in_a_legend(
    key: str,
) -> None:
    with pytest.raises(ValidationError):
        LegendReading.model_validate({"legend": [], key: "x"})
    with pytest.raises(ValidationError):
        LegendReading.model_validate({"legend": [{**ENTRY, key: "x"}]})


def test_a_blank_legend_entry_is_dropped_and_counted() -> None:
    r = LegendReading.model_validate(
        {
            "legend": [
                ENTRY,
                {"mark": "*", "wording": "  ", "evidence": "* = status-1"},
                {"mark": "*", "wording": "status-1", "evidence": ""},
            ]
        }
    )
    assert r.dropped_blank == 2
    assert len(r.cleaned().legend) == 1 and r.cleaned().dropped_blank == 0


def test_a_blank_mark_is_null_and_the_entry_is_kept() -> None:
    for mark in (None, "", "   "):
        r = LegendReading.model_validate({"legend": [{**ENTRY, "mark": mark}]})
        assert r.legend[0].mark is None and r.dropped_blank == 0
        assert len(r.cleaned().legend) == 1


def test_the_legend_prompt_is_the_owners_file_verbatim() -> None:
    assert hashlib.sha256(PROMPT.read_bytes()).hexdigest() == PROMPT_SHA256
    assert SYSTEM == PROMPT.read_text(encoding="utf-8")
    assert PROMPT_VERSION == "legend-v1"
